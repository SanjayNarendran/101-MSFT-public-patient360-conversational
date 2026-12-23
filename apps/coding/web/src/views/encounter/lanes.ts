// The strip's lanes. Each lane draws one kind of evidence on the shared time axis (kit TimeAxis layers), registers the
// marks a person can point at, says what it reads at the playhead (the monitor numbers in the label column), and lists
// the moments the replay rings. Templates pick and order the lanes (lanesFor at the bottom).

import type { EncounterDetail, LabSeries, MedGiven, Note, Signal, Transcript, VitalSeries } from '../../api';
import { clamp, fmtDate, fmtNum, fmtSpan, fmtTime, toMs, wallNow, type HatchColor, type Palette } from '../../kit';
import { codeText, conflictFindings, isProvider, leadSpan, NOTE_KIND, pc08Clock, pc08Stamps, pc08Tip, sentence, shortExclusion, turnsOf, words, X, type CodeRow, type EncX, type Pc08 } from './model';

export type GroupId = 'where' | 'body' | 'results' | 'care' | 'pathb' | 'voice' | 'notes' | 'codes';
export const GROUP_LABEL: Record<GroupId, string> = {
  where: 'Where', body: 'Body', results: 'Results', care: 'Care given', pathb: 'Clinical indicators', voice: 'Voice',
  notes: 'Signed notes', codes: 'Codes',
};

export interface Fonts { mono: string; small: string; smallM: string; body: string; bodyM: string; bodyI: string; cond: string; condL: string; r: number }
export interface Hit {
  x0: number; y0: number; x1: number; y1: number; kind: string; id: string;
  tip?: () => (string | Node)[]; click?: boolean;
}
export interface DrawCtx {
  g: CanvasRenderingContext2D; C: Palette; H: Record<HatchColor, CanvasPattern>; F: Fonts;
  x: (t: number) => number; t: (x: number) => number; x0: number; x1: number; top: number; h: number;
  tp: number; revealing: boolean; T0: number; T1: number; t0: number; t1: number; r: number;
  hit(h: Hit): void; known(ts: number): boolean; split(draw: () => void): void;
  sel: string | null;
}
export interface Readout { value: string; unit?: string; tone?: 'accent' | 'blue' | 'ink' | 'faint'; sub?: string }
export interface Moment { ts: number; kind: string; id: string; text: string; ring?: 'accent' | 'blue' | 'text' }
export interface Lane {
  id: string; group: GroupId; label: string; unit?: string; h: number; min: number; flex?: number;
  draw(c: DrawCtx): void; readout?(tp: number): Readout | null; moments?(): Moment[];
}

export const GHOST = 0.13;

// Drawing helpers -------------------------------------------------------------------------------------------------------

const tw = (g: CanvasRenderingContext2D, s: string) => g.measureText(s).width;
const w0 = tw;

export function ellipsize(g: CanvasRenderingContext2D, s: string, max: number): string {
  if (max <= 8) return '';
  if (tw(g, s) <= max) return s;
  let lo = 0, hi = s.length;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (tw(g, `${s.slice(0, m)}…`) <= max) lo = m; else hi = m - 1; }
  return lo ? `${s.slice(0, lo).trimEnd()}…` : '';
}

function knock(c: DrawCtx, s: string, x: number, y: number, color: string, font: string, align: CanvasTextAlign = 'left'): number {
  const { g } = c;
  g.font = font;
  const w = tw(g, s);
  const x0 = align === 'center' ? x - w / 2 : align === 'right' ? x - w : x;
  g.fillStyle = c.C.bg;
  g.fillRect(x0 - 2, y - 10 * c.r, w + 4, 13 * c.r);
  g.fillStyle = color;
  g.textAlign = 'left';
  g.fillText(s, x0, y);
  return w;
}

function seriesScale(values: number[], bands: { from: number | null; to: number | null }[], pad = 0.12): [number, number] {
  let lo = Math.min(...values), hi = Math.max(...values);
  for (const b of bands) {
    if (b.from != null && b.from < hi * 1.25) hi = Math.max(hi, b.from);
    if (b.to != null && b.to > lo * 0.8) lo = Math.min(lo, b.to);
  }
  if (hi - lo < 1e-6) { hi += 1; lo -= 1; }
  const p = (hi - lo) * pad;
  return [lo - p, hi + p];
}

const lastAt = <T extends { ts: string }>(pts: T[], tp: number): T | null => {
  let out: T | null = null;
  for (const p of pts) { if (toMs(p.ts) <= tp) out = p; else break; }
  return out;
};

const short = (name: string) => name.replace(/,? (MD|DO|RN|RD|LDN|CMA|NP|PA)\b.*$/, '').replace(/^(\w)\w+ /, '$1. ');

/** Labels laid left to right that skip one when it would overlap the last in its row. */
const lowerFirst = (t: string) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

class Rows {
  private ends: number[];
  constructor(n: number, private gap = 8) { this.ends = new Array(n).fill(-Infinity); }
  place(x: number, w: number): number { for (let i = 0; i < this.ends.length; i++) if (x >= this.ends[i]! + this.gap) { this.ends[i] = x + w; return i; } return -1; }
  /** Place in the first row free at x; when none is, in the row that frees first, just after its last label (a label
   *  is moved, never dropped). Returns the row and where the label starts. */
  shift(x: number, w: number): [number, number] {
    const k = this.place(x, w);
    if (k >= 0) return [k, x];
    let best = 0;
    for (let i = 1; i < this.ends.length; i++) if (this.ends[i]! < this.ends[best]!) best = i;
    const at = this.ends[best]! + this.gap;
    this.ends[best] = at + w;
    return [best, at];
  }
}

/** Words broken into lines that fit maxW, at most n lines (the last shortened with an ellipsis). */
function wrapText(g: CanvasRenderingContext2D, text: string, maxW: number, n: number): string[] {
  const words = text.split(/\s+/).filter(Boolean);
  const out: string[] = [];
  let cur = '';
  for (let i = 0; i < words.length; i++) {
    const next = cur ? `${cur} ${words[i]}` : words[i]!;
    if (tw(g, next) <= maxW || !cur) { cur = next; continue; }
    out.push(cur);
    cur = words[i]!;
    if (out.length === n - 1) { cur = words.slice(i).join(' '); break; }
  }
  if (cur) out.push(cur);
  return out.slice(0, n).map((l, i) => (i === n - 1 ? ellipsize(g, l, maxW) : l));
}

// Where: units and patient class ------------------------------------------------------------------------------------------

const UNIT_SHORT: [RegExp, string][] = [
  [/^Emergency Department$/i, 'ED'], [/^Progressive Care Unit$/i, 'Progressive care'], [/^Medical Unit (.+)$/i, 'Medical $1'],
  [/^Observation Unit$/i, 'Observation unit'], [/^Labor and Delivery$/i, 'Labor and delivery'], [/^L&D triage$/i, 'Triage'],
  [/^Obstetric OR$/i, 'OR'], [/^Obstetric PACU$/i, 'PACU'], [/^Mother-Baby Unit$/i, 'Mother-baby'],
];
const unitShort = (u: string) => { for (const [re, to] of UNIT_SHORT) if (re.test(u)) return u.replace(re, to); return u; };

export function adtLane(e: EncX): Lane {
  const segs: { a: number; b: number; label: string; cls?: string }[] = [];
  const marks: { ts: number; text: string }[] = [];
  const end = toMs(e.discharge_ts ?? e.now_ts);
  const adt = e.adt ?? [];
  if (adt.length) {
    let cur: { a: number; label: string; cls?: string } | null = null;
    for (const r of adt) {
      const t = toMs(r.ts);
      if (r.event === 'arrival' || r.event === 'transfer') {
        if (cur) segs.push({ ...cur, b: t });
        cur = { a: t, label: unitShort(r.unit), cls: r.patient_class };
      } else if (r.event.endsWith('_order')) {
        marks.push({ ts: t, text: r.event === 'observation_order' ? 'Observation order' : 'Inpatient order' });
      } else if (r.event === 'discharge') {
        if (cur) segs.push({ ...cur, b: t });
        cur = null;
      }
    }
    if (cur) segs.push({ ...cur, b: end });
  } else if (e.surgery) {
    const s = e.surgery;
    segs.push({ a: toMs(e.admit_ts), b: toMs(s.in_room), label: 'Pre-op' }, { a: toMs(s.in_room), b: toMs(s.out_of_room), label: 'Operating room' },
      { a: toMs(s.out_of_room), b: end, label: 'Recovery' });
  } else {
    const where = e.location?.name ?? e.hospital.short ?? e.hospital.name;
    segs.push({ a: toMs(e.admit_ts), b: end, label: e.setting === 'clinic' ? `Office visit · ${where}` : where });
  }
  const midnights: number[] = [];
  const d = new Date(toMs(e.admit_ts));
  d.setHours(24, 0, 0, 0);
  for (let t = d.getTime(); t < end; t += 864e5) midnights.push(t);
  const counts = e.setting === 'observation' || e.template === 'emergency';
  return {
    id: 'adt', group: 'where', label: counts ? 'Where · midnights' : 'Where', h: 22, min: 20,
    draw(c) {
      const { g, C, F } = c;
      const y = c.top + 3, hh = c.h - 6;
      segs.forEach((s, i) => {
        const xa = c.x(s.a), xb = c.x(s.b);
        if (xb < c.x0 || xa > c.x1) return;
        c.split(() => { g.fillStyle = i % 2 ? C.surface3 : C.surface2; g.fillRect(xa, y, Math.max(1, xb - xa - 1), hh); });
        c.hit({ x0: xa, y0: y, x1: xb, y1: y + hh, kind: 'adt', id: String(i), tip: () => [s.label, ` · ${fmtTime(s.a)} to ${fmtTime(s.b)}`] });
      });
      midnights.forEach((t, i) => {
        const x = Math.round(c.x(t)) + 0.5;
        if (x < c.x0 || x > c.x1) return;
        g.strokeStyle = counts ? C.text2 : C.borderStrong;
        g.beginPath(); g.moveTo(x, c.top); g.lineTo(x, c.top + c.h); g.stroke();
        if (counts && c.known(t)) knock(c, `midnight ${i + 1}`, x + 4, c.top + c.h - 6 * c.r, C.text, F.mono);
      });
      for (const m of marks) {
        if (!c.known(m.ts)) continue;
        const x = c.x(m.ts);
        g.fillStyle = C.text;
        g.beginPath(); g.moveTo(x - 4, c.top + c.h); g.lineTo(x + 4, c.top + c.h); g.lineTo(x, c.top + c.h - 6); g.closePath(); g.fill();
        c.hit({ x0: x - 5, y0: c.top, x1: x + 5, y1: c.top + c.h, kind: 'adt-mark', id: m.text, tip: () => [m.text, ` · ${fmtTime(m.ts)}`] });
      }
      g.font = F.small;
      segs.forEach((s) => {
        const xa = Math.max(c.x(s.a), c.x0), xb = c.x(s.b);
        const lab = ellipsize(g, s.label, xb - xa - 12);
        if (lab && c.known(s.a)) { g.fillStyle = C.text2; g.fillText(lab, xa + 6, y + hh - 4 * c.r); }
      });
    },
    moments: () => marks.map((m) => ({ ts: m.ts, kind: 'adt-mark', id: m.text, text: `${m.text} at ${fmtTime(m.ts)}.` })),
  };
}

// Body: vitals ------------------------------------------------------------------------------------------------------------

/** UCUM annotations ("{score}") are for machines; the readout leaves them out. */
const cleanUnit = (u: string | null | undefined): string => (u ?? '').replace(/\{[^}]*\}/g, '').trim();

export function vitalLane(series: VitalSeries, extras: { o2?: VitalSeries; cam?: VitalSeries; label?: string } = {}): Lane {
  const s = { ...series, unit: cleanUnit(series.unit) };
  const pts = s.points.filter((p) => p.value != null).map((p) => ({ t: toMs(p.ts), v: p.value, ts: p.ts }));
  const [lo, hi] = seriesScale(pts.map((p) => p.v), s.bands);
  const inBand = (v: number) => s.bands.some((b) => (b.from == null || v >= b.from) && (b.to == null || v <= b.to));
  const o2 = extras.o2 ? extras.o2.points.map((p) => ({ t: toMs(p.ts), on: p.value === 1 || /cannula|mask|nasal|high/i.test((p as { text?: string }).text ?? ''), text: (p as { text?: string }).text ?? '' })) : [];
  const cam = extras.cam ? extras.cam.points.map((p) => ({ t: toMs(p.ts), pos: p.value === 1 })) : [];
  const dec = s.measure === 'temp_c' ? 1 : 0;
  return {
    id: `vital:${s.measure}`, group: 'body', label: extras.label ?? s.label, unit: s.unit, h: o2.length ? 40 : 30, min: o2.length ? 34 : 22, flex: 1,
    draw(c) {
      const { g, C } = c;
      // The oxygen bar and its words keep a band of their own under the trace
      const padB = o2.some((p) => p.on) ? 14 * c.r : 0;
      const y = (v: number) => c.top + c.h - 3 - padB - ((v - lo) / (hi - lo)) * (c.h - 6 - padB);
      // Clinical bands, hatched
      for (const b of s.bands) {
        const ya = b.from == null ? c.top + c.h : y(b.from), yb = b.to == null ? c.top : y(b.to);
        const top = clamp(Math.min(ya, yb), c.top, c.top + c.h), bot = clamp(Math.max(ya, yb), c.top, c.top + c.h);
        if (bot - top < 1) continue;
        g.save(); g.globalAlpha = 0.2; g.fillStyle = c.H.accent; g.fillRect(c.x0, top, c.x1 - c.x0, bot - top); g.restore();
        const edge = b.from != null ? y(b.from) : y(b.to!);
        if (edge > c.top && edge < c.top + c.h) {
          g.strokeStyle = C.accent; g.globalAlpha = 0.45; g.beginPath(); g.moveTo(c.x0, Math.round(edge) + 0.5); g.lineTo(c.x1, Math.round(edge) + 0.5); g.stroke(); g.globalAlpha = 1;
        }
      }
      if (o2.length) {
        c.split(() => {
          for (let i = 0; i < o2.length; i++) {
            const p = o2[i]!;
            if (!p.on) continue;
            const b = o2.slice(i + 1).find((q) => !q.on)?.t ?? c.T1;
            g.fillStyle = C.blue;
            g.fillRect(c.x(p.t), c.top + c.h - 3, c.x(b) - c.x(p.t), 3);
          }
        });
      }
      const trace = () => {
        g.beginPath();
        pts.forEach((p, i) => { const X = c.x(p.t), Y = y(p.v); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.stroke();
      };
      c.split(() => {
        g.lineJoin = 'round';
        g.strokeStyle = C.text2; g.lineWidth = 1.4 * c.r; trace();
        for (const b of s.bands) {
          const ya = b.from == null ? c.top + c.h : y(b.from), yb = b.to == null ? c.top : y(b.to);
          g.save(); g.beginPath(); g.rect(c.x0, Math.min(ya, yb), c.x1 - c.x0, Math.abs(ya - yb)); g.clip();
          g.strokeStyle = C.accent; g.lineWidth = 2 * c.r; trace(); g.restore();
        }
        g.lineWidth = 1;
      });
      // The oxygen bar says what it is, on top of the trace: the device the record names, in the bar or just after it
      for (let i = 0; i < o2.length; i++) {
        const p = o2[i]!;
        if (!p.on || !c.known(p.t)) continue;
        const b = o2.slice(i + 1).find((q) => !q.on)?.t ?? c.T1;
        const words = p.text && !/^oxygen/i.test(p.text) ? `Oxygen, ${p.text}` : p.text || 'Oxygen';
        const xa = Math.max(c.x(p.t), c.x0) + 2, xb = Math.min(c.x(b), c.x1);
        g.font = c.F.mono;
        // The words centred over the span they name, kept inside the lane
        const device = sentence(words.replace(/^Oxygen, /, ''));
        const shorter = w0(g, words) + 4 <= xb - xa || w0(g, device) + 4 > xb - xa ? words : device;
        const w = tw(g, shorter);
        const at = clamp((xa + xb) / 2 - w / 2, c.x0 + 2, c.x1 - w - 2);
        knock(c, shorter, at, c.top + c.h - 5 * c.r, C.blue, c.F.mono);
        c.hit({ x0: c.x(p.t), y0: c.top + c.h - 14 * c.r, x1: Math.max(xb, at != null ? at + w : xb), y1: c.top + c.h, kind: 'vital', id: `o2:${p.t}`, tip: () => [words, ` · ${fmtTime(p.t)} to ${fmtTime(b)}`] });
      }
      for (const p of cam) {
        if (!p.pos || !c.known(p.t)) continue;
        const X = c.x(p.t);
        g.strokeStyle = C.accent; g.lineWidth = 1.5; g.beginPath(); g.arc(X, c.top + 8 * c.r, 4 * c.r, 0, Math.PI * 2); g.stroke(); g.lineWidth = 1;
        c.hit({ x0: X - 6, y0: c.top, x1: X + 6, y1: c.top + 16, kind: 'vital', id: `cam:${p.t}`, tip: () => ['CAM-ICU positive', ` · ${fmtTime(p.t)}`] });
      }
      // Pointing at the trace shows the nearest reading
      for (const p of pts) {
        const X = c.x(p.t);
        if (X < c.x0 - 2 || X > c.x1 + 2) continue;
        c.hit({ x0: X - 3, y0: c.top, x1: X + 3, y1: c.top + c.h, kind: 'vital', id: `${s.measure}:${p.ts}`,
          tip: () => [`${s.label} ${fmtNum(p.v, dec ? 'dec1' : 'int')} ${s.unit}`, ` · ${fmtTime(p.t)}`, ...(inBand(p.v) ? [` · ${s.bands.find((b) => (b.from == null || p.v >= b.from) && (b.to == null || p.v <= b.to))?.label ?? ''}`] : [])] });
      }
    },
    readout(tp) {
      const p = lastAt(pts.map((q) => ({ ...q, ts: q.ts })), tp);
      if (!p) return null;
      const dev = o2.length ? [...o2].reverse().find((q) => q.t <= tp) : null;
      const camNow = cam.length ? [...cam].reverse().find((q) => q.t <= tp) : null;
      return { value: fmtNum(p.v, dec ? 'dec1' : 'int'), unit: s.unit, tone: inBand(p.v) ? 'accent' : 'ink',
        sub: dev ? (dev.on ? dev.text || 'oxygen' : 'room air') : camNow ? `CAM-ICU ${camNow.pos ? 'positive' : 'negative'}` : undefined };
    },
  };
}

/** Births: each blood pressure reading as a bar from diastolic to systolic, with the severe range hatched and the
 *  treatment window from the confirming reading to the first dose. */
export function bpLane(e: EncX): Lane | null {
  const sbp = e.lanes.vitals.find((v) => v.measure === 'sbp'), dbp = e.lanes.vitals.find((v) => v.measure === 'dbp');
  if (!sbp || !dbp) return null;
  const d = new Map(dbp.points.map((p) => [p.ts, p.value]));
  const pts = sbp.points.map((p) => ({ t: toMs(p.ts), s: p.value, d: d.get(p.ts) ?? null, ts: p.ts })).filter((p) => p.d != null) as { t: number; s: number; d: number; ts: string }[];
  // The severe range as the server's bands give it; with no band served, none is drawn
  const SEV_S = sbp.bands.find((b) => b.kind === 'severe')?.from ?? null, SEV_D = dbp.bands.find((b) => b.kind === 'severe')?.from ?? null;
  const lo = 40, hi = Math.max(180, ...pts.map((p) => p.s + 6));
  const pc08 = e.quality?.pc08 as Pc08 | undefined;
  const clock = pc08 ? pc08Clock(pc08) : null;
  const severe = (p: { s: number; d: number }) => (SEV_S != null && p.s >= SEV_S) || (SEV_D != null && p.d >= SEV_D);
  return {
    id: 'bp', group: 'body', label: 'Blood pressure', unit: 'mmHg', h: 80, min: 56, flex: 2,
    draw(c) {
      const { g, C, F } = c;
      // The PC-08 bracket keeps a clear band of its own under the readings
      const padB = pc08?.first_treatment ? 16 * c.r : 0;
      const y = (v: number) => c.top + c.h - 2 - padB - ((v - lo) / (hi - lo)) * (c.h - 4 - padB);
      if (SEV_S != null) {
        g.save(); g.globalAlpha = 0.55; g.fillStyle = c.H.accent; g.fillRect(c.x0, c.top, c.x1 - c.x0, y(SEV_S) - c.top); g.restore();
        g.setLineDash([3, 3]);
        g.strokeStyle = C.accent; g.globalAlpha = 0.6;
        for (const v of [SEV_S, SEV_D]) { if (v == null) continue; const Y = Math.round(y(v)) + 0.5; g.beginPath(); g.moveTo(c.x0, Y); g.lineTo(c.x1, Y); g.stroke(); }
        g.setLineDash([]); g.globalAlpha = 1;
        // On the hatch, the words sit on a plate of the background so they keep their contrast
        knock(c, `${SEV_S}${SEV_D != null ? `/${SEV_D}` : ''} severe`, c.x0 + 4, y(SEV_S) - 3, C.accent, F.mono);
      }
      // PC-08 as the server reports it: its timestamps drawn where they fall, its minutes in its own words
      if (pc08?.first_treatment) {
        const t = toMs(pc08.first_treatment);
        const start = clock?.start ?? pc08.first_severe ?? pc08.confirmed ?? null;
        if (c.known(t) && start) {
          const a = toMs(start), xa = c.x(a), xt = c.x(t), Y = c.top + c.h - 8 * c.r;
          g.strokeStyle = C.blue; g.lineWidth = 2;
          g.beginPath(); g.moveTo(xa, Y); g.lineTo(xt, Y); g.stroke(); g.lineWidth = 1;
          g.fillStyle = C.blue;
          for (const ts of [pc08.first_severe, pc08.confirmed]) if (ts) g.fillRect(c.x(toMs(ts)) - 1, Y - 4, 2, 8);
          g.fillRect(xt - 1, Y - 5, 2, 10);
          // Where the server starts and stops the clock, each by its own field, then its minutes and result
          const stamps = pc08Stamps(pc08);
          const from = stamps.find((x) => x.ts === start), stop = stamps.find((x) => x.key === 'first_treatment');
          // The minutes and result in a line; the timestamps are the bracket's own ticks (and in its tooltip)
          const said = pc08.summary ?? [
            clock ? `${clock.minutes} min from the ${from?.words ?? clock.from.replace(/^the /, '')} to the ${stop?.words ?? 'first treatment'}` : [from ? `${fmtTime(toMs(from.ts))} ${from.words}` : '', stop ? `${fmtTime(t)} ${stop.words}` : ''].filter(Boolean).join(' → '),
            pc08.met == null ? '' : `PC-08 ${pc08.met ? 'met' : 'not met'}`].filter(Boolean).join(' · ');
          g.font = F.small;
          knock(c, ellipsize(g, said, c.x1 - Math.max(xt + 6, c.x0 + 4) - 4), Math.max(xt + 6, c.x0 + 4), Y + 4 * c.r, C.blue, F.small);
          c.hit({ x0: Math.min(xa, xt) - 4, y0: Y - 8, x1: xt + 4, y1: Y + 8, kind: 'pc08', id: 'pc08', tip: () => pc08Tip(pc08) });
        }
      }
      c.split(() => {
        for (const p of pts) {
          const X = Math.round(c.x(p.t)) + 0.5;
          g.strokeStyle = severe(p) ? C.accent : C.text2; g.lineWidth = severe(p) ? 2 : 1.3;
          g.beginPath(); g.moveTo(X, y(p.s)); g.lineTo(X, y(p.d)); g.stroke();
        }
        g.lineWidth = 1;
      });
      for (const p of pts) {
        const X = c.x(p.t);
        c.hit({ x0: X - 3, y0: y(p.s) - 3, x1: X + 3, y1: y(p.d) + 3, kind: 'vital', id: `bp:${p.ts}`, tip: () => [`${p.s}/${p.d} mmHg`, ` · ${fmtTime(p.t)}`, severe(p) ? ' · severe range' : ''] });
      }
    },
    readout(tp) {
      const p = lastAt(pts, tp);
      return p ? { value: `${p.s}/${p.d}`, unit: 'mmHg', tone: severe(p) ? 'accent' : 'ink' } : null;
    },
  };
}

// Results: labs ---------------------------------------------------------------------------------------------------------

export function labLane(series: LabSeries, opts: { label?: string; drop?: boolean; transfusion?: number | null } = {}): Lane {
  const s = { ...series, unit: cleanUnit(series.unit) };
  const pts = s.points.filter((p) => p.value != null).map((p) => ({ t: toMs(p.ts), v: p.value as number, flag: p.flag, ts: p.ts, before: (p as { text?: string }).text === 'before this stay' }));
  const inStay = pts.filter((p) => !p.before);
  const vmax = Math.max(...pts.map((p) => p.v));
  const ths = s.thresholds.filter((t) => t.value <= vmax * 1.3);
  const [lo, hi] = seriesScale(pts.map((p) => p.v).concat(ths.map((t) => t.value)), []);
  const dec = vmax < 20 ? (vmax < 3 ? 2 : 1) : 0;
  const fmt = (v: number) => fmtNum(v, dec === 2 ? 'dec2' : dec === 1 ? 'dec1' : 'int');
  const first = inStay[0];
  const minP = inStay.reduce((m, p) => (p.v < m.v ? p : m), inStay[0] ?? { v: 0, t: 0, ts: '', flag: null, before: false });
  const maxP = inStay.reduce((m, p) => (p.v > m.v ? p : m), inStay[0] ?? { v: 0, t: 0, ts: '', flag: null, before: false });
  const lastP = inStay[inStay.length - 1];
  const show = new Set([opts.drop ? first : maxP, opts.drop ? minP : null, lastP].filter(Boolean));
  return {
    id: `lab:${s.test}`, group: 'results', label: opts.label ?? s.label, unit: s.unit, h: 28, min: 22, flex: 0.6,
    draw(c) {
      const { g, C, F } = c;
      const y = (v: number) => c.top + c.h - 4 - ((v - lo) / (hi - lo)) * (c.h - 8);
      g.setLineDash([2, 3]); g.strokeStyle = C.borderStrong; g.font = F.mono;
      for (const th of ths) {
        const Y = Math.round(y(th.value)) + 0.5;
        if (Y < c.top || Y > c.top + c.h) continue;
        g.beginPath(); g.moveTo(c.x0, Y); g.lineTo(c.x1, Y); g.stroke();
      }
      g.setLineDash([]);
      c.split(() => {
        g.strokeStyle = C.text2; g.lineWidth = 1.2;
        g.beginPath();
        inStay.forEach((p, i) => { const X = c.x(p.t), Y = y(p.v); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.stroke(); g.lineWidth = 1;
        for (const p of inStay) {
          g.fillStyle = p.flag ? C.accent : C.text;
          g.beginPath(); g.arc(c.x(p.t), y(p.v), 2.6 * c.r, 0, Math.PI * 2); g.fill();
        }
      });
      for (const p of inStay) {
        if (!show.has(p) || !c.known(p.t)) continue;
        const X = c.x(p.t);
        knock(c, fmt(p.v), X + 5, Math.max(c.top + 10 * c.r, Math.min(c.top + c.h - 1, y(p.v) + 4 * c.r)), p.flag ? C.accent : C.text2, F.mono);
      }
      if (opts.drop && first && minP && minP.v < first.v && c.known(minP.t)) {
        knock(c, `${fmt(first.v)} → ${fmt(minP.v)}, −${fmt(first.v - minP.v)} ${s.unit}`, c.x(minP.t) + 40 * c.r, c.top + c.h - 2, C.accent, F.smallM);
      }
      if (opts.transfusion && c.known(opts.transfusion)) { g.fillStyle = C.accent; g.fillRect(c.x(opts.transfusion) - 1, c.top, 2, c.h); }
      g.font = F.mono;
      let lastY = -Infinity;
      for (const th of [...ths].sort((a, b) => y(a.value) - y(b.value))) {
        const Y = y(th.value);
        if (Y < c.top + 6 || Y > c.top + c.h || Y - lastY < 11 * c.r) continue;
        lastY = Y;
        knock(c, fmt(th.value), c.x1 - 2, Y + 3.5 * c.r, C.faint, F.mono, 'right');
      }
      for (const p of pts) {
        const X = c.x(p.t);
        c.hit({ x0: X - 4, y0: c.top, x1: X + 4, y1: c.top + c.h, kind: 'lab', id: `${s.test}:${p.ts}`,
          tip: () => [`${s.label} ${fmt(p.v)} ${s.unit}`, ` · ${fmtTime(p.t)}`, p.before ? ' · before this stay' : '', p.flag ? ` · flagged ${p.flag}` : ''] });
      }
    },
    readout(tp) {
      const p = lastAt(pts, tp);
      // A value from before the stay reads as the baseline it is, beside its unit (the sub line shows on tall lanes only)
      return p ? { value: fmt(p.v), unit: p.before ? 'baseline' : s.unit, tone: p.flag ? 'accent' : 'ink', sub: p.before ? 'before the stay' : undefined } : null;
    },
  };
}

/** Cultures and other results in words, with the time from arrival to the first antibiotic. */
export function culturesLane(e: EncX): Lane | null {
  const rows = e.lanes.labs.filter((l) => /culture|gbs/.test(l.test)).flatMap((l) => l.points.map((p) => ({ t: toMs(p.ts), test: l.test, label: l.label, text: (p as { text?: string }).text ?? '', ts: p.ts })));
  if (!rows.length) return null;
  rows.sort((a, b) => a.t - b.t);
  const firstAbx = e.lanes.meds.find((m) => m.group === 'antibiotic');
  const arrival = toMs(e.admit_ts);
  // The result's status is the first word the laboratory gives it ("Final: ..."); its words are the first sentence
  const final = (r: { text: string }) => /^final\b/i.test(r.text);
  const collected = (r: { text: string }) => /\bcollected\b/i.test(r.text);
  const rank = (r: { text: string }) => (final(r) ? 0 : /^preliminary\b/i.test(r.text) ? 1 : 2);
  // A result in a few words that keep its meaning: the specimen and how many sets ("Blood cultures ×2: no growth at 66
  // hours"), a stain with its first finding ("Sputum Gram stain: many PMNs"), a final with its organism
  const NUM: Record<string, number> = { one: 1, two: 2, three: 3, four: 4 };
  const setsOf = (test: string) => {
    const got = rows.filter((x) => x.test === test && collected(x));
    const said = got.map((x) => /\b(one|two|three|four|\d+) sets\b/i.exec(x.text)?.[1]).find(Boolean);
    return said ? NUM[said.toLowerCase()] ?? Number(said) : got.length;
  };
  const shortText = (r: { test: string; label: string; text: string }) => {
    const first = r.text.split(/\.(\s|$)/)[0]!.trim();
    const m = /^(?:both sets|all sets|set \d+|(final|preliminary|gram stain))\s*:\s*(.*)$/i.exec(first);
    if (!m) return first;
    const specimen = r.label.replace(/\s+cultures?$/i, '');
    if (m[1] && /gram/i.test(m[1])) return `${specimen} Gram stain: ${m[2]!.split(',')[0]!.trim()}`;
    if (m[1]) return `${r.label}, ${m[1].toLowerCase()}: ${m[2]}`;
    const n = setsOf(r.test);
    return `${r.label}${n > 1 ? ` ×${n}` : ''}: ${m[2]!.split(',')[0]!.trim()}`;
  };
  // A result the next one restates with new numbers ("no growth at 18 hours", then "at 42 hours") yields its words to it
  const pattern = (r: { text: string }) => r.text.replace(/\d+/g, '#');
  const restated = (r: { t: number; test: string; text: string }, upTo: (t: number) => boolean) =>
    rows.some((q) => q.test === r.test && q.t > r.t && upTo(q.t) && (pattern(q) === pattern(r) || (/^preliminary\b/i.test(r.text) && final(q))));
  return {
    id: 'cultures', group: 'results', label: 'Cultures, antibiotic', h: 36, min: 30,
    draw(c) {
      const { g, C, F } = c;
      const Y = c.top + 12 * c.r;
      for (const r of rows) {
        const X = c.x(r.t);
        g.globalAlpha = c.known(r.t) ? 1 : GHOST;
        g.strokeStyle = final(r) ? C.accent : C.text2; g.lineWidth = final(r) ? 2 : 1.2;
        g.beginPath(); g.moveTo(X, Y - 7 * c.r); g.lineTo(X, Y + 2); g.stroke(); g.lineWidth = 1;
        g.globalAlpha = 1;
        c.hit({ x0: X - 4, y0: c.top, x1: X + 4, y1: c.top + c.h / 2, kind: 'lab', id: `${r.test}:${r.ts}`, tip: () => [`${r.label}`, ` · ${fmtTime(r.t)}`, ` · ${r.text}`] });
      }
      // The first antibiotic's clock along the bottom; its words take their room on the lower text row first
      const Yb = c.top + c.h - 6 * c.r;
      const taken: [number, number][][] = [[], []];
      if (firstAbx) {
        const ta = toMs(firstAbx.ts);
        if (c.known(ta)) {
          const xa = c.x(arrival), xb = c.x(ta);
          g.strokeStyle = C.blue; g.lineWidth = 2; g.beginPath(); g.moveTo(xa, Yb); g.lineTo(xb, Yb); g.stroke(); g.lineWidth = 1;
          g.fillStyle = C.blue; g.fillRect(xa - 1, Yb - 4, 2, 8); g.fillRect(xb - 1, Yb - 5, 2, 10);
          const w = knock(c, `First antibiotic ${fmtSpan(ta - arrival)} after arrival`, xb + 6, Yb + 4 * c.r, C.blue, F.small);
          taken[1]!.push([Math.min(xa, xb) - 4, xb + 6 + w]);
          c.hit({ x0: xa, y0: Yb - 6, x1: xb + 4, y1: Yb + 6, kind: 'abx', id: 'abx', tip: () => [`${firstAbx.drug} ${firstAbx.dose} ${firstAbx.unit} ${firstAbx.route}`, ` · ${fmtTime(ta)}, ${fmtSpan(ta - arrival)} after arrival`] });
        }
      }
      // Words for the results (final first), each where it was reported, on the upper row or else the lower one, as many
      // as fit without touching; a result its successor restates gives way to it
      const rowsY = [Y, Yb + 4 * c.r];
      for (const r of rows.filter((x) => !collected(x) && c.known(x.t) && !restated(x, (t) => c.known(t))).sort((a, b) => rank(a) - rank(b) || a.t - b.t)) {
        const X = c.x(r.t) + 4;
        g.font = final(r) ? F.smallM : F.small;
        const room = Math.min(c.x1 - X - 4, rank(r) ? 300 * c.r : 420 * c.r);
        const s2 = ellipsize(g, shortText(r), room), w = tw(g, s2);
        if (!s2 || w < 30 * c.r) continue;
        const k = taken.findIndex((row) => !row.some(([a, b]) => X < b + 10 && X + w > a - 10));
        if (k < 0) continue;
        taken[k]!.push([X, X + w]);
        if (k === 1) { g.strokeStyle = final(r) ? C.accent : C.text2; g.beginPath(); g.moveTo(Math.round(X - 4) + 0.5, Y + 2); g.lineTo(Math.round(X - 4) + 0.5, Yb - 6 * c.r); g.stroke(); }
        knock(c, s2, X, rowsY[k]!, final(r) ? C.accent : C.text2, g.font);
      }
    },
    moments: () => rows.filter(final).map((r) => ({ ts: r.t, kind: 'lab', id: `${r.test}:${r.ts}`, text: `${shortText(r)}.`, ring: 'accent' as const })),
  };
}

/** Sepsis: the SOFA points of the first 24 hours, organ by organ, from the payer policy check. */
export function sofaLane(e: EncX): Lane | null {
  const k = (e.checks ?? []).find((x) => (x.detail as { worst_first_24h?: unknown } | undefined)?.worst_first_24h);
  if (!k) return null;
  const det = k.detail as { worst_first_24h: Record<string, { points: number | null; value?: string; note?: string; ref?: string }>; systemic_rise?: number; threshold?: number; baseline?: { total: number } };
  const ORG: [string, string][] = [['renal', 'Kidney'], ['cns', 'Brain'], ['cardiovascular', 'Heart'], ['coagulation', 'Clotting'], ['liver', 'Liver'], ['respiratory', 'Lungs']];
  const a = toMs(e.admit_ts);
  return {
    id: 'sofa', group: 'body', label: 'SOFA, first day', h: 24, min: 22,
    draw(c) {
      const { g, C, F } = c;
      const xa = c.x(a), xb = c.x(a + 864e5), Y = c.top + c.h / 2;
      g.strokeStyle = C.borderStrong;
      g.beginPath(); g.moveTo(xa + 0.5, c.top + 3); g.lineTo(xa + 0.5, c.top + c.h - 3); g.moveTo(xb + 0.5, c.top + 3); g.lineTo(xb + 0.5, c.top + c.h - 3); g.stroke();
      g.globalAlpha = c.known(a + 3600e3) ? 1 : GHOST;
      let x = Math.max(c.x0, xa) + 6;
      const sq = 7 * c.r;
      for (const [key, name] of ORG) {
        const o = det.worst_first_24h[key];
        if (!o) continue;
        const pts = o.points;
        g.font = F.small; g.fillStyle = pts ? C.text : C.text2;
        g.fillText(name, x, Y + 4 * c.r);
        const x0 = x;
        x += tw(g, name) + 5;
        if (pts == null) { g.font = F.mono; g.fillStyle = C.faint; g.fillText('–', x, Y + 4 * c.r); x += tw(g, '–') + 14; }
        else {
          for (let i = 0; i < 4; i++) {
            if (i < pts) { g.fillStyle = C.accent; g.fillRect(x, Y - sq / 2, sq, sq); }
            else { g.strokeStyle = C.borderStrong; g.strokeRect(x + 0.5, Y - sq / 2 + 0.5, sq - 1, sq - 1); }
            x += sq + 2;
          }
          x += 12;
        }
        c.hit({ x0: x0 - 2, y0: c.top, x1: x - 8, y1: c.top + c.h, kind: 'sofa', id: key, tip: () => [`${name}: ${pts == null ? 'no points' : `${pts} point${pts === 1 ? '' : 's'}`}`, o.value ? ` · ${o.value}` : '', o.note ? ` · ${o.note}` : ''] });
      }
      if (det.systemic_rise != null) {
        g.font = F.cond; g.fillStyle = C.accent;
        g.fillText(`+${det.systemic_rise}`, x, Y + 5 * c.r);
        x += tw(g, `+${det.systemic_rise}`) + 6;
      }
      const parts = [det.baseline?.total != null ? `baseline ${det.baseline.total}` : '', det.threshold != null ? `threshold ${det.threshold}` : ''].filter(Boolean);
      g.font = F.small; g.fillStyle = C.text2;
      if (parts.length) g.fillText(ellipsize(g, parts.join(' · '), c.x1 - x - 4), x, Y + 4 * c.r);
      g.globalAlpha = 1;
    },
  };
}

// Births: labor, blood loss ------------------------------------------------------------------------------------------------

export function laborLane(e: EncX): Lane | null {
  const L = e.lanes.labor;
  if (!L) return null;
  const pts = L.cervix.map((p) => ({ t: toMs(p.ts), v: p.cm, ts: p.ts }));
  const st = new Map(L.station.map((p) => [p.ts, p.value]));
  const Lx = L as typeof L & { labor_start_ts?: string; induction_start_ts?: string; epidural_ts?: string; rom_ts?: string; cesarean_decision_ts?: string; incision_ts?: string; mvu?: { ts: string; value: number }[] };
  // A signal that cites cervical checks (the server's arrest of dilation): its band spans the checks it cites, in its words
  const cervixSig = e.lanes.signals.find((sg) => sg.indicators.filter((i) => /^flowsheet:cervix/.test(i.ref)).length >= 2);
  const cites = (cervixSig?.indicators ?? []).filter((i) => /^flowsheet:cervix/.test(i.ref) && i.ref.includes('@'))
    .map((i) => ({ t: toMs(i.ref.split('@')[1]!), v: Number(i.value) })).filter((x) => Number.isFinite(x.t) && Number.isFinite(x.v));
  const arrest = cervixSig && cites.length >= 2
    ? { a: Math.min(...cites.map((x) => x.t)), b: Math.max(...cites.map((x) => x.t)), v: cites[0]!.v, label: cervixSig.label, id: cervixSig.signal_id, ts: toMs(cervixSig.ts) }
    : null;
  const marks = ([['induction_start_ts', 'Induction'], ['labor_start_ts', 'Labor'], ['epidural_ts', 'Epidural'], ['rom_ts', 'Membranes'], ['cesarean_decision_ts', 'Decision']] as const)
    .map(([k, label]) => ({ t: Lx[k] ? toMs(Lx[k]!) : NaN, label })).filter((m) => Number.isFinite(m.t));
  return {
    id: 'labor', group: 'body', label: 'Labor curve', unit: 'cm', h: 104, min: 66, flex: 3,
    draw(c) {
      const { g, C, F } = c;
      const y = (v: number) => c.top + c.h - 6 - (v / 10) * (c.h - 16);
      g.font = F.mono; g.fillStyle = C.faint;
      const top = new Rows(2, 6);
      for (const v of [0, 10]) {
        const Y = Math.round(y(v)) + 0.5;
        g.strokeStyle = v === 10 ? C.borderStrong : C.grid;
        g.beginPath(); g.moveTo(c.x0, Y); g.lineTo(c.x1, Y); g.stroke();
        if (v) { g.fillText('10 cm', c.x0 + 3, Y - 2); top.place(c.x0 + 3, tw(g, '10 cm')); }
      }
      if (arrest && c.known(arrest.b)) {
        const xa = c.x(arrest.a), xb = c.x(arrest.b), Y = y(arrest.v);
        g.save(); g.globalAlpha = 0.8; g.fillStyle = c.H.accent; g.fillRect(xa, Y - 9 * c.r, xb - xa, 18 * c.r); g.restore();
        g.strokeStyle = C.accent; g.strokeRect(xa + 0.5, Y - 9 * c.r + 0.5, xb - xa - 1, 18 * c.r - 1);
        // The signal's own words sit past the end of labor, where the curve leaves the lane empty
        g.font = F.smallM;
        const txt = ellipsize(g, arrest.label, Math.max(120, c.x1 - Math.max(c.x(toMs(L.delivery_ts)) + 10 * c.r, xb + 8) - 6));
        const tx = Math.min(Math.max(c.x(toMs(L.delivery_ts)) + 10 * c.r, xb + 8), c.x1 - tw(g, txt) - 4);
        g.strokeStyle = C.accent; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(xb, Y + 0.5); g.lineTo(tx - 4, Y + 0.5); g.stroke(); g.setLineDash([]);
        knock(c, txt, tx, Y + 4 * c.r, C.accent, F.smallM);
        c.hit({ x0: xa, y0: Y - 10, x1: xb, y1: Y + 10, kind: 'signal', id: arrest.id, click: true, tip: () => [arrest.label, ` · ${fmtTime(arrest.a)} to ${fmtTime(arrest.b)}`] });
      }
      c.split(() => {
        g.strokeStyle = C.text; g.lineWidth = 2 * c.r; g.lineJoin = 'round';
        g.beginPath();
        pts.forEach((p, i) => { const X = c.x(p.t), Y = y(p.v); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.stroke(); g.lineWidth = 1;
        for (const p of pts) { g.fillStyle = C.text; g.beginPath(); g.arc(c.x(p.t), y(p.v), 3.2 * c.r, 0, Math.PI * 2); g.fill(); }
      });
      g.font = F.mono;
      const lab = new Rows(1, 4);
      for (const p of pts) {
        if (!c.known(p.t)) continue;
        const s = st.get(p.ts);
        const txt = `${p.v}`;
        const X = c.x(p.t), w = tw(g, txt);
        if (lab.place(X - w / 2, w) >= 0) knock(c, txt, X, y(p.v) + 15 * c.r, C.text2, F.mono, 'center');
        c.hit({ x0: X - 5, y0: y(p.v) - 5, x1: X + 5, y1: y(p.v) + 5, kind: 'cervix', id: p.ts, tip: () => [`Cervix ${p.v} cm`, s != null ? `, station ${s}` : '', ` · ${fmtTime(p.t)}`] });
      }
      for (const m of marks) {
        const X = Math.round(c.x(m.t)) + 0.5;
        if (X < c.x0 || X > c.x1) continue;
        g.strokeStyle = C.borderStrong; g.beginPath(); g.moveTo(X, c.top); g.lineTo(X, c.top + c.h); g.stroke();
        g.font = F.small;
        const s = m.label, w = tw(g, s);
        // Two tiers; a milestone too close to the last on both moves right, joined to its line by a short leader
        const [row, x0] = top.shift(Math.min(X + 3, c.x1 - w - 2), w);
        const x = Math.min(x0, c.x1 - w - 2), yb = c.top + (11 + row * 14) * c.r;
        if (!c.known(m.t)) continue;
        if (x - X > 5) { g.strokeStyle = C.borderStrong; g.beginPath(); g.moveTo(X, yb - 4 * c.r); g.lineTo(x - 2, yb - 4 * c.r); g.stroke(); }
        knock(c, s, x, yb, C.text2, F.small);
        c.hit({ x0: X - 3, y0: c.top, x1: x + w, y1: yb + 3 * c.r, kind: 'labor-mark', id: m.label, tip: () => [`${m.label}, ${fmtTime(m.t)}`] });
      }
      if (Lx.mvu?.length) {
        for (const m of Lx.mvu) {
          const X = c.x(toMs(m.ts));
          if (!c.known(toMs(m.ts))) continue;
          const hh = (m.value / 300) * 10 * c.r;
          g.fillStyle = m.value >= 200 ? C.text2 : C.faint;
          g.fillRect(X - 1.5, c.top + c.h - hh, 3, hh);
        }
      }
    },
    readout(tp) {
      const p = lastAt(pts, tp);
      if (!p) return null;
      const s = st.get(p.ts);
      return { value: `${p.v}`, unit: 'cm', tone: arrest && tp >= arrest.a && tp <= arrest.b + 60e3 && p.v === arrest.v ? 'accent' : 'ink', sub: s != null ? `station ${s}` : undefined };
    },
    moments: () => arrest ? [{ ts: arrest.ts, kind: 'signal', id: arrest.id, text: `${arrest.label}.`, ring: 'accent' }] : [],
  };
}

export function qblLane(e: EncX): Lane | null {
  const L = e.lanes.labor;
  if (!L || !L.qbl.length) return null;
  const pts = [{ t: toMs(L.delivery_ts), v: 0 }, ...L.qbl.map((p) => ({ t: toMs(p.ts), v: p.ml }))];
  // The threshold: a number the server sends, else the one its blood-loss signal names ("1,000 mL or more"); none drawn otherwise
  const sig = e.lanes.signals.find((sg) => sg.indicators.some((i) => /^flowsheet:qbl/.test(i.ref)));
  const named = sig ? /([\d,]+)\s*mL/.exec(sig.label) : null;
  const LINE: number | null = (L as { qbl_threshold_ml?: number }).qbl_threshold_ml ?? (named ? Number(named[1]!.replace(/,/g, '')) : null);
  const sigT = sig ? toMs(sig.ts) : null;
  const max = Math.max(LINE ? LINE * 1.4 : 0, ...pts.map((p) => p.v)) || 1;
  return {
    id: 'qbl', group: 'body', label: 'Blood loss (QBL)', unit: 'mL', h: 50, min: 32, flex: 1,
    draw(c) {
      const { g, C, F } = c;
      const y = (v: number) => c.top + c.h - 3 - (v / max) * (c.h - 8);
      const Y1 = LINE != null ? Math.round(y(LINE)) + 0.5 : null;
      if (Y1 != null) {
        g.setLineDash([4, 3]); g.strokeStyle = C.accent; g.beginPath(); g.moveTo(c.x0, Y1); g.lineTo(c.x1, Y1); g.stroke(); g.setLineDash([]);
        knock(c, `${fmtNum(LINE!)} mL`, c.x0 + 4, Y1 - 3, C.accent, F.mono);
      }
      c.split(() => {
        g.beginPath();
        g.moveTo(c.x(pts[0]!.t), y(0));
        for (const p of pts) g.lineTo(c.x(p.t), y(p.v));
        const last = pts[pts.length - 1]!;
        g.lineTo(c.x(c.T1), y(last.v)); g.lineTo(c.x(c.T1), y(0)); g.closePath();
        g.save(); g.globalAlpha = 0.28; g.fillStyle = C.text2; g.fill(); g.restore();
        g.strokeStyle = C.text; g.lineWidth = 1.6; g.beginPath();
        pts.forEach((p, i) => { const X = c.x(p.t), Y = y(p.v); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.lineTo(c.x(c.T1), y(last.v)); g.stroke(); g.lineWidth = 1;
        if (Y1 != null) {
          g.save(); g.beginPath(); g.rect(c.x0, c.top, c.x1 - c.x0, Y1 - c.top); g.clip();
          g.beginPath(); g.moveTo(c.x(pts[0]!.t), y(0));
          for (const p of pts) g.lineTo(c.x(p.t), y(p.v));
          g.lineTo(c.x(c.T1), y(last.v)); g.lineTo(c.x(c.T1), y(0)); g.closePath();
          g.globalAlpha = 0.9; g.fillStyle = c.H.accent; g.fill(); g.restore();
        }
      });
      // The server's signal where it fired, in its own words
      if (sig && sigT != null && c.known(sigT)) {
        const X = c.x(sigT), v = [...pts].reverse().find((p) => p.t <= sigT)?.v ?? 0, Ys = Y1 ?? y(v);
        g.strokeStyle = C.accent; g.lineWidth = 1.6; g.beginPath(); g.arc(X, Ys, 4.5 * c.r, 0, Math.PI * 2); g.stroke(); g.lineWidth = 1;
        g.font = F.smallM;
        knock(c, ellipsize(g, sig.label, c.x1 - X - 14), X + 8, Ys - 5 * c.r, C.accent, F.smallM);
        c.hit({ x0: X - 6, y0: Ys - 6, x1: X + 6, y1: Ys + 6, kind: 'signal', id: sig.signal_id, click: true, tip: () => [sig.label, ` · ${fmtTime(sigT)}`] });
      }
      for (const p of pts.slice(1)) {
        const X = c.x(p.t);
        c.hit({ x0: X - 4, y0: c.top, x1: X + 4, y1: c.top + c.h, kind: 'qbl', id: String(p.t), tip: () => [`${fmtNum(p.v)} mL`, ` · ${fmtTime(p.t)}`] });
      }
    },
    readout(tp) {
      if (tp < pts[0]!.t) return null;
      const p = [...pts].reverse().find((q) => q.t <= tp);
      return p ? { value: fmtNum(p.v), unit: 'mL', tone: LINE != null && p.v >= LINE ? 'accent' : 'ink' } : null;
    },
    moments: () => sig && sigT != null ? [{ ts: sigT, kind: 'signal', id: sig.signal_id, text: `${sig.label}.`, ring: 'accent' }] : [],
  };
}

/** Births: the calendar days of labor, which the 2027 CPT labor codes follow (one code a day). Hatched while they are only
 *  how the 2027 rules would see it; solid when the stay is repriced under CPT 2027. */
export function laborDaysLane(e: EncX): Lane | null {
  const L = e.lanes.labor as (EncX['lanes']['labor'] & { labor_start_ts?: string; calendar_days_note?: string }) | null;
  if (!L?.calendar_days?.length) return null;
  const start = L.labor_start_ts ? toMs(L.labor_start_ts) : toMs(e.admit_ts);
  const end = toMs(L.delivery_ts);
  const repriced = e.versions.mode === 'reprice' && e.pro_claim?.year === 'CY2027';
  const days = L.calendar_days.map((d) => {
    const mid = toMs(`${d.date}T00:00:00`);
    return { ...d, a: Math.max(start, mid), b: Math.min(end, mid + 864e5) };
  });
  return {
    id: 'labor-days', group: 'body', label: repriced ? 'Labor days, CPT 2027' : 'Labor days, 2027 codes', h: 22, min: 20,
    draw(c) {
      const { g, C, F } = c;
      const y = c.top + 3, hh = c.h - 6;
      for (const d of days) {
        if (!c.known(d.a)) continue;
        const xa = c.x(d.a), xb = c.x(Math.min(d.b, c.revealing ? Math.max(d.a, c.tp) : d.b));
        if (repriced) { g.fillStyle = C.blueSoft; g.fillRect(xa, y, xb - xa, hh); }
        else { g.save(); g.globalAlpha = 0.7; g.fillStyle = c.H.blue; g.fillRect(xa, y, xb - xa, hh); g.restore(); }
        g.strokeStyle = C.blue; g.lineWidth = repriced ? 1.4 : 1;
        if (!repriced) g.setLineDash([3, 2]);
        g.strokeRect(xa + 0.5, y + 0.5, Math.max(2, xb - xa - 1), hh - 1); g.setLineDash([]); g.lineWidth = 1;
        g.font = F.smallM;
        const full = `${d.code_2027} ${d.level}${repriced ? ` · ${fmtDate(d.date).replace(/ \d{4}$/, '')}` : ''}`, room = xb - xa - 10;
        const lab = tw(g, full) <= room ? full : tw(g, d.code_2027) <= room ? d.code_2027 : '';
        if (lab) knock(c, lab, xa + 5, y + hh - 4 * c.r, C.blue, F.smallM);
        c.hit({ x0: xa, y0: y, x1: xb, y1: y + hh, kind: 'day', id: d.date, tip: () => [`${d.code_2027}, ${fmtDate(d.date)}: ${d.reason}`, L.calendar_days_note ? ` · ${L.calendar_days_note}` : ''] });
      }
    },
    moments: () => days.slice(1).map((d) => ({ ts: d.a, kind: 'day', id: d.date, text: `${fmtDate(d.date)}: ${d.code_2027}${d.reason ? `, ${lowerFirst(d.reason)}` : ''}`, ring: 'blue' as const })),
  };
}

export function fhrLane(e: EncX): Lane | null {
  const L = e.lanes.labor as (EncounterDetail['lanes']['labor'] & { fhr?: { ts: string; category: number }[] }) | null;
  if (!L?.fhr?.length) return null;
  const pts = L.fhr.map((p) => ({ t: toMs(p.ts), c: p.category }));
  const end = toMs(L.delivery_ts);
  return {
    id: 'fhr', group: 'body', label: 'Fetal heart rate', h: 20, min: 16,
    draw(c) {
      const { g, C, F } = c;
      // Runs of one category read as one segment, named by its category where it has room
      const runs: { a: number; b: number; c: number }[] = [];
      pts.forEach((p, i) => {
        const b = Math.min(pts[i + 1]?.t ?? end, end);
        const last = runs[runs.length - 1];
        if (last && last.c === p.c) last.b = b; else runs.push({ a: p.t, b, c: p.c });
      });
      const hh = Math.min(12 * c.r, c.h - 4), y0 = c.top + (c.h - hh) / 2;
      c.split(() => {
        for (const r of runs) {
          const xa = c.x(r.a), w = Math.max(1, c.x(r.b) - xa - 1);
          g.fillStyle = r.c === 1 ? C.neutral : r.c === 2 ? C.warn : C.accent;
          g.fillRect(xa, y0, w, hh);
        }
      });
      g.font = F.mono;
      for (const r of runs) {
        const xa = Math.max(c.x(r.a), c.x0), xb = Math.min(c.x(r.b), c.x1);
        const txt = `Cat ${['', 'I', 'II', 'III'][r.c] ?? r.c}`;
        if (!c.known(r.a) || xb - xa < tw(g, txt) + 10) continue;
        g.fillStyle = r.c === 1 ? C.text : C.bg;
        g.fillText(txt, xa + 5, y0 + hh - 3 * c.r);
      }
      c.hit({ x0: c.x(pts[0]!.t), y0: c.top, x1: c.x(end), y1: c.top + c.h, kind: 'fhr', id: 'fhr', tip: () => [`Category ${[...new Set(pts.map((p) => p.c))].join(', ')} tracing until delivery`] });
    },
    readout(tp) {
      const p = [...pts].reverse().find((q) => q.t <= tp);
      return p && tp <= end ? { value: ['', 'I', 'II', 'III'][p.c] ?? String(p.c), unit: 'category', tone: p.c > 1 ? 'accent' : 'ink' } : null;
    },
  };
}

// Care given: medicines, orders, the operation ------------------------------------------------------------------------------

const KEY_GROUPS: Record<string, string[]> = {
  sepsis: ['antibiotic', 'vasopressor', 'fluid'], respiratory: ['antibiotic', 'vasopressor'], heart_failure: ['diuretic', 'antihypertensive'],
  surgery: ['antibiotic', 'anesthesia', 'analgesic'], emergency: ['antibiotic'], births: ['antihypertensive', 'magnesium', 'uterotonic', 'hemostatic', 'blood', 'antibiotic'],
  newborn: ['newborn'], clinic: [], generic: ['antibiotic', 'vasopressor', 'blood'],
};

function medColor(C: Palette, g: string): string {
  if (g === 'antibiotic') return C.blue;
  if (g === 'blood' || g === 'vasopressor') return C.accent;
  if (g === 'uterotonic' || g === 'hemostatic' || g === 'antihypertensive' || g === 'magnesium' || g === 'diuretic') return C.text;
  return C.text2;
}

const drugName = (d: string) => {
  const s = d.replace(/ tromethamine| extended release| sulfate(?= \d)?|, ophthalmic.*| \(.*\)/gi, '').replace(/^packed red blood cells$/i, 'Red cells');
  return s.charAt(0).toUpperCase() + s.slice(1);
};

export function medsLane(e: EncX, opts: { withheld?: { t: number; text: string } | null; orders?: boolean } = {}): Lane | null {
  const meds = e.lanes.meds;
  if (!meds.length) return null;
  const key = new Set(KEY_GROUPS[e.template] ?? KEY_GROUPS.generic);
  const isInfusion = (m: MedGiven) => /continuous|infusion|\/hr|\/min/i.test(`${m.route} ${m.unit} ${m.dose}`);
  const stops = e.lanes.orders.filter((o) => /discontinue/i.test(o.detail));
  const end = toMs(e.discharge_ts ?? e.now_ts);
  const infusions: { a: number; b: number; m: MedGiven; rate: number | null }[] = [];
  const doses: { t: number; m: MedGiven }[] = [];
  meds.forEach((m, i) => {
    if (!isInfusion(m)) { doses.push({ t: toMs(m.ts), m }); return; }
    const word = m.drug.split(' ')[0]!.toLowerCase();
    const next = meds.slice(i + 1).find((n) => n.drug.split(' ')[0]!.toLowerCase() === word);
    const stop = stops.find((o) => toMs(o.ts) > toMs(m.ts) && o.detail.toLowerCase().includes(word));
    const b = Math.min(next ? toMs(next.ts) : Infinity, stop ? toMs(stop.ts) : Infinity, end);
    const rate = /mU\/min/.test(m.unit) ? parseFloat(m.dose) : null;
    infusions.push({ a: toMs(m.ts), b: Number.isFinite(b) ? b : end, m, rate });
  });
  const orders = opts.orders ? e.lanes.orders.filter((o) => !/_result$/.test(o.kind)) : [];
  // Each key drug is named once, at its first dose or the start of its infusion, in time order; two tracks when there
  // are more than three, and a name that finds no room moves right with a leader to its tick rather than dropping
  const firsts: { t: number; name: string; text: string; group: string }[] = [];
  for (const m of [...meds].sort((a, b) => toMs(a.ts) - toMs(b.ts))) {
    if (!key.has(m.group)) continue;
    const name = drugName(m.drug);
    if (firsts.some((f) => f.name === name)) continue;
    firsts.push({ t: toMs(m.ts), name, text: m.group === 'blood' ? `${name}, ${m.dose}` : name, group: m.group });
  }
  const tracks = firsts.length > 3 ? 2 : 1;
  const extra = (tracks - 1) * 12;
  return {
    id: 'meds', group: 'care', label: orders.length ? 'Medicines, orders' : 'Medicines given', h: (orders.length ? 52 : 44) + extra, min: (orders.length ? 44 : 36) + extra, flex: 0.15,
    draw(c) {
      const { g, C, F } = c;
      const tickY = c.top + (16 + extra) * c.r, ordY = c.top + c.h - 5 * c.r;
      const infBase = orders.length ? ordY - 8 * c.r : c.top + c.h - 3;
      const maxRate = Math.max(1, ...infusions.map((i) => i.rate ?? 0));
      c.split(() => {
        for (const inf of infusions) {
          const hh = inf.rate != null ? 3 + (inf.rate / maxRate) * 8 * c.r : 3;
          const col = key.has(inf.m.group) ? medColor(C, inf.m.group) : C.faint;
          const xa = c.x(inf.a), w = Math.max(1, c.x(inf.b) - xa);
          // A soft band with a firm top edge: the rate reads without a heavy block in either theme
          g.fillStyle = col; g.globalAlpha = 0.28;
          g.fillRect(xa, infBase - hh, w, hh);
          g.globalAlpha = 0.9; g.fillRect(xa, infBase - hh, w, 1.2);
          g.globalAlpha = 1;
        }
      });
      for (const inf of infusions) {
        c.hit({ x0: c.x(inf.a), y0: infBase - 12, x1: c.x(inf.b), y1: infBase + 1, kind: 'med', id: `inf:${inf.m.ts}:${inf.m.drug}`,
          tip: () => [`${drugName(inf.m.drug)} ${inf.m.dose} ${inf.m.unit}`, ` · ${fmtTime(inf.a)} to ${fmtTime(inf.b)}`, (inf.m as MedGiven & { reason?: string }).reason ? ` · ${(inf.m as MedGiven & { reason?: string }).reason}` : ''] });
      }
      for (const d of doses) {
        const X = Math.round(c.x(d.t)) + 0.5;
        if (X < c.x0 - 4 || X > c.x1 + 4) continue;
        const isKey = key.has(d.m.group), known = c.known(d.t);
        g.globalAlpha = known ? 1 : GHOST;
        g.strokeStyle = isKey ? medColor(C, d.m.group) : C.faint;
        g.lineWidth = isKey ? 2 : 1;
        g.beginPath(); g.moveTo(X, tickY); g.lineTo(X, tickY + (isKey ? 12 : 7) * c.r); g.stroke();
        g.lineWidth = 1; g.globalAlpha = 1;
        c.hit({ x0: X - 3, y0: c.top, x1: X + 3, y1: tickY + 13 * c.r, kind: 'med', id: `dose:${d.m.ts}:${d.m.drug}`,
          tip: () => [`${drugName(d.m.drug)} ${d.m.dose} ${d.m.unit} ${d.m.route}`, ` · ${fmtTime(d.t)}`, (d.m as MedGiven & { reason?: string }).reason ? ` · ${(d.m as MedGiven & { reason?: string }).reason}` : ''] });
      }
      // Names: placed for every key drug whether known yet or not, so none moves as the replay reveals the others
      const lab = new Rows(tracks, 8);
      for (const f of firsts) {
        const X = Math.round(c.x(f.t)) + 0.5;
        g.font = f.group === 'blood' ? F.smallM : F.small;
        const w = tw(g, f.text);
        const [row, x0] = lab.shift(Math.min(X + 3, c.x1 - w - 2), w);
        const x = Math.min(x0, c.x1 - w - 2);
        if (!c.known(f.t) || x + w < c.x0 || X > c.x1 + 4) continue;
        const yb = c.top + (11 + row * 12) * c.r;
        if (x - X > 6) { g.strokeStyle = medColor(C, f.group); g.globalAlpha = 0.6; g.beginPath(); g.moveTo(X, tickY); g.lineTo(X, yb - 4 * c.r); g.lineTo(x - 2, yb - 4 * c.r); g.stroke(); g.globalAlpha = 1; }
        knock(c, f.text, Math.max(x, c.x0 + 2), yb, medColor(C, f.group), g.font);
      }
      if (opts.withheld && c.known(opts.withheld.t)) {
        const X = c.x(opts.withheld.t) + 70 * c.r;
        g.strokeStyle = C.text2; g.setLineDash([2, 2]); g.strokeRect(X - 4, tickY + 1, 8, 8); g.setLineDash([]);
        knock(c, opts.withheld.text, X + 7, tickY + 9 * c.r, C.text2, F.small);
      }
      const olab = new Rows(1, 10);
      for (const o of orders) {
        const t = toMs(o.ts), X = c.x(t);
        if (X < c.x0 - 4 || X > c.x1 + 4) continue;
        const L = ORDER_LABEL[o.kind];
        g.globalAlpha = c.known(t) ? 1 : GHOST;
        g.fillStyle = L ? C.text2 : C.faint;
        g.beginPath(); g.moveTo(X, ordY - 3.5); g.lineTo(X + 3.5, ordY); g.lineTo(X, ordY + 3.5); g.lineTo(X - 3.5, ordY); g.closePath(); g.fill();
        g.globalAlpha = 1;
        if (L && c.known(t) && /admission|observation|surgery|transfusion|discharge/.test(o.kind)) {
          g.font = F.small;
          const w = tw(g, L), at = X + 6 + w > c.x1 - 2 ? X - 6 - w : X + 6;
          if (olab.place(at, w) >= 0) knock(c, L, at, ordY + 4 * c.r, C.text2, F.small);
        }
        c.hit({ x0: X - 5, y0: ordY - 6, x1: X + 5, y1: ordY + 6, kind: 'order', id: `${o.ts}:${o.kind}`, tip: () => [o.detail, ` · ${fmtTime(t)}`] });
      }
    },
    moments: () => doses.filter((d) => d.m.group === 'blood').map((d) => ({ ts: d.t, kind: 'med', id: `dose:${d.m.ts}:${d.m.drug}`, text: `${drugName(d.m.drug)}: ${d.m.dose} ${d.m.unit} transfused.`, ring: 'accent' as const })),
  };
}

const ORDER_LABEL: Record<string, string> = {
  admission: 'Admit', observation: 'Observation', surgery: 'Surgery', transfusion: 'Transfuse', discharge: 'Discharge', consult: 'Consult',
  imaging: 'Imaging', request: 'Request', order_set: 'Order set', referral: 'Referral',
};

export function ordersLane(e: EncX): Lane | null {
  const rows = e.lanes.orders.filter((o) => !/_result$/.test(o.kind));
  if (!rows.length) return null;
  return {
    id: 'orders', group: 'care', label: 'Orders', h: 18, min: 14,
    draw(c) {
      const { g, C, F } = c;
      const Y = c.top + c.h / 2;
      const lab = new Rows(1, 10);
      for (const o of rows) {
        const t = toMs(o.ts), X = c.x(t);
        if (X < c.x0 - 4 || X > c.x1 + 4) continue;
        g.globalAlpha = c.known(t) ? 1 : GHOST;
        g.fillStyle = ORDER_LABEL[o.kind] ? C.text : C.faint;
        g.beginPath(); g.moveTo(X, Y - 4); g.lineTo(X + 4, Y); g.lineTo(X, Y + 4); g.lineTo(X - 4, Y); g.closePath(); g.fill();
        g.globalAlpha = 1;
        const L = ORDER_LABEL[o.kind];
        if (L && c.known(t) && /admission|observation|surgery|transfusion|discharge/.test(o.kind)) {
          g.font = F.small;
          const w = tw(g, L), at = X + 6 + w > c.x1 - 2 ? X - 6 - w : X + 6;
          if (lab.place(at, w) >= 0) knock(c, L, at, Y + 4 * c.r, C.text2, F.small);
        }
        c.hit({ x0: X - 5, y0: c.top, x1: X + 5, y1: c.top + c.h, kind: 'order', id: `${o.ts}:${o.kind}`, tip: () => [o.detail, ` · ${fmtTime(t)}`] });
      }
    },
  };
}

/** Surgery: the operating timeline and the procedure pair inside it. */
export function orLane(e: EncX, rows: CodeRow[]): Lane | null {
  const s = e.surgery;
  if (!s) return null;
  const T = (k: keyof NonNullable<EncX['surgery']>) => toMs(s[k] as string);
  const pair = rows.filter((r) => r.fam === 'cpt' && r.billed);
  const finals = e.codes.final as { code: string; modifiers?: string[] }[];
  const modsOf = (code: string) => finals.find((f) => f.code === code)?.modifiers ?? [];
  const ruleOf = (fid: string | null) => (e.findings.find((f) => f.finding_id === fid) as { rule?: { decides?: string; citation?: string } } | undefined)?.rule ?? null;
  return {
    id: 'or', group: 'care', label: 'The operation', h: 96, min: 84,
    draw(c) {
      const { g, C, F } = c;
      const thin = 6 * c.r;
      const band = (a: number, b: number, y: number, fill: string, label: string) => {
        const xa = c.x(a), xb = c.x(b);
        c.split(() => { g.fillStyle = fill; g.fillRect(xa, y, xb - xa, thin); });
        g.font = F.mono; g.fillStyle = C.faint;
        if (c.known(a)) { const w = tw(g, label); g.fillText(label, xa - w - 6 > c.x0 ? xa - w - 6 : xb + 6, y + thin); }
      };
      band(T('anesthesia_start'), T('anesthesia_end'), c.top + 4 * c.r, C.text2, 'ANESTHESIA');
      band(T('in_room'), T('out_of_room'), c.top + 15 * c.r, C.text, 'IN THE ROOM');
      g.font = F.mono;
      const ticks = new Rows(1, 6);
      for (const [k, label] of [['timeout', 'Time-out'], ['incision', 'Incision'], ['procedure_end', 'Closed']] as const) {
        const X = Math.round(c.x(T(k))) + 0.5;
        if (!c.known(T(k))) continue;
        g.strokeStyle = C.text; g.beginPath(); g.moveTo(X, c.top + 13 * c.r); g.lineTo(X, c.top + 29 * c.r); g.stroke();
        const txt = `${label} ${fmtTime(T(k))}`, w = tw(g, txt);
        if (ticks.place(X + 3, w) >= 0) knock(c, txt, X + 3, c.top + 32 * c.r, C.text2, F.mono);
        c.hit({ x0: X - 4, y0: c.top, x1: X + 4, y1: c.top + 32 * c.r, kind: 'or', id: k, tip: () => [label, ` · ${fmtTime(T(k))}`] });
      }
      const bh = 18 * c.r, y0 = c.top + 40 * c.r;
      const xa = c.x(T('incision')), xb = c.x(T('procedure_end'));
      pair.forEach((r, i) => {
        const y = y0 + i * (bh + 4 * c.r);
        const known = c.known(T('incision'));
        const bad = r.status !== 'coded' && r.badFrom != null && c.known(r.badFrom);
        g.globalAlpha = known ? 1 : GHOST;
        if (bad) { g.strokeStyle = C.accent; g.lineWidth = 1.8; g.strokeRect(xa + 1, y + 1, xb - xa - 2, bh - 2); g.lineWidth = 1; }
        else { g.fillStyle = C.neutral; g.fillRect(xa, y, xb - xa, bh); }
        g.globalAlpha = 1;
        if (!known) return;
        const mods = modsOf(r.code);
        g.font = F.smallM;
        const code = `${r.code}${mods.length ? `-${mods.join('-')}` : ''}`;
        knock(c, code, xb + 8, y + bh - 5 * c.r, bad ? C.accent : C.text, F.smallM);
        const cx = xb + 14 + tw(g, code);
        g.font = F.small;
        const rule = bad ? ruleOf(r.findingId) : null;
        // The code's title, then why it is wrong in the edit's own words (never the title twice)
        knock(c, ellipsize(g, `${r.label}${bad && r.why ? ` · ${r.why}` : ''}`, c.x1 - cx - 4), cx, y + bh - 5 * c.r, bad ? C.accent : C.text2, F.small);
        c.hit({ x0: xa, y0: y, x1: xb + 420 * c.r, y1: y + bh, kind: 'code', id: r.id, click: true, tip: () => [`${code} ${r.label}`, rule?.citation ? ` · ${rule.citation}` : ''] });
      });
    },
    moments: () => [{ ts: T('incision'), kind: 'or', id: 'incision', text: `Incision at ${fmtTime(T('incision'))}${pair.length ? `: ${pair.map((r) => r.code).join(', ')} on the surgeon's claim` : ''}.` }],
  };
}

/** Emergency: the three elements of medical decision making, as documented and as billed. */
const MDM_LEVELS = ['straightforward', 'low', 'moderate', 'high'];

/** The decision-making sentences from the elements: the level two of three reach, and why the billed level falls short. */
export function mdmWords(m: NonNullable<EncX['mdm']>): { supported: string; billed: string | null } {
  // Which elements sit at each code's level, from the levels the server gives the elements; the rule itself is the
  // server's sentence (m.rule), shown beside these
  const lvl = (s: string) => Math.max(0, MDM_LEVELS.indexOf(s === 'minimal' ? 'straightforward' : s));
  const levelOf = (code: string) => Math.min(3, Math.max(0, Number(code.slice(-1)) - 2));
  const at = (k: number) => m.elements.filter((el) => lvl(el.level) >= k).map((el) => el.element.toLowerCase());
  const list = (xs: string[]) => (xs.length > 1 ? `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}` : xs[0] ?? '');
  const sup = levelOf(m.supported), sAt = at(sup);
  const supported = `${m.supported} supported · ${sAt.length ? `${list(sAt)} at ${MDM_LEVELS[sup]} or above` : `no element at ${MDM_LEVELS[sup]}`}`;
  if (m.billed === m.supported) return { supported, billed: null };
  const bil = levelOf(m.billed), bAt = at(bil);
  return { supported, billed: `${m.billed} billed · ${bAt.length ? `${bAt.length === 1 ? 'only ' : ''}${list(bAt)} at ${MDM_LEVELS[bil]}` : `no element at ${MDM_LEVELS[bil]}`}` };
}

/** Decision making shows where it decides the level: an emergency visit, or any visit whose level it moves. */
const mdmMatters = (e: EncX): boolean => !!e.mdm && (e.template === 'emergency' || e.mdm.billed !== e.mdm.supported);

export function mdmLane(e: EncX): Lane | null {
  const m = e.mdm;
  if (!m || !mdmMatters(e)) return null;
  const LV = MDM_LEVELS;
  const ed = e.lanes.notes.find((n) => n.kind === 'ed');
  const at = ed ? toMs(ed.signed_ts ?? ed.service_from) : toMs(e.admit_ts);
  const lvl = (s: string) => Math.max(0, LV.indexOf(s === 'minimal' ? 'straightforward' : s));
  const billedLv = Math.min(3, Math.max(0, Number(m.billed.slice(-1)) - 2));
  const words = mdmWords(m);
  return {
    id: 'mdm', group: 'care', label: 'Decision making', h: 78, min: 72,
    draw(c) {
      const { g, C, F } = c;
      const lw = 70 * c.r, cw = 50 * c.r, head = 13 * c.r, rh = (c.h - head - 4) / 3;
      const gx = clamp(c.x(at) - lw - 4 * cw - 300 * c.r, c.x0 + 4, c.x1 - lw - 4 * cw - 320 * c.r), gy = c.top + head;
      g.globalAlpha = c.known(at) ? 1 : GHOST;
      g.font = F.mono; g.fillStyle = C.faint;
      ['MIN', 'LOW', 'MOD', 'HIGH'].forEach((l, i) => g.fillText(ellipsize(g, l, cw - 4), gx + lw + i * cw, c.top + 9 * c.r));
      m.elements.forEach((el, r) => {
        const y = gy + r * rh;
        g.font = F.small; g.fillStyle = C.text2; g.fillText(el.element, gx, y + rh - 4 * c.r);
        for (let i = 0; i < 4; i++) {
          const x = gx + lw + i * cw;
          g.fillStyle = i === lvl(el.level) ? C.blue : i < lvl(el.level) ? C.surface3 : C.surface2;
          g.fillRect(x, y + 2, cw - 4, rh - 4);
        }
        c.hit({ x0: gx, y0: y, x1: gx + lw + 4 * cw, y1: y + rh, kind: 'mdm', id: el.element, tip: () => [`${el.element}: ${el.level}`, ` · ${el.basis}`] });
      });
      const bx = gx + lw + billedLv * cw;
      g.strokeStyle = C.accent; g.lineWidth = 1.6; g.strokeRect(bx - 1.5, gy + 0.5, cw + 0.5, rh * 3 - 1); g.lineWidth = 1;
      const tx = gx + lw + 4 * cw + 12 * c.r;
      g.font = F.cond; g.fillStyle = C.blue; g.fillText(words.supported, tx, c.top + 18 * c.r);
      if (words.billed) { g.font = F.small; g.fillStyle = C.accent; g.fillText(words.billed, tx, c.top + 36 * c.r); }
      g.font = F.small; g.fillStyle = C.text2;
      const why = [m.rule, ...m.elements.map((el) => `${el.element}: ${el.basis.replace(/_/g, ' ').replace(/^\w/, (ch) => ch.toLowerCase())}`)].filter(Boolean).join(' · ');
      wrapText(g, why, c.x1 - tx - 6, 2).forEach((ln, i) => g.fillText(ln, tx, c.top + ((words.billed ? 53 : 36) + i * 14) * c.r));
      g.globalAlpha = 1;
    },
  };
}

// Path B: signals --------------------------------------------------------------------------------------------------------

/** The criteria a signal applies, by name and version ("SIRS criteria, 1992"), never its registry id. */
export const signalRule = (s: Signal): string => `${SIG_SHORT[s.rule_id] ?? 'Clinical'} criteria, version ${s.version}`;

const SIG_SHORT: Record<string, string> = {
  'SIG-SIRS': 'SIRS', 'SIG-SOFA': 'SOFA', 'SIG-KDIGO': 'Kidney injury', 'SIG-ENCEPHALOPATHY': 'Mental status', 'SIG-LACTATE': 'Lactate',
  'SIG-HYPOXEMIA': 'Hypoxemia', 'SIG-SEVERE-HTN': 'Severe pressure', 'SIG-PPH': 'Blood loss', 'SIG-ABLA': 'Hemoglobin drop',
  'SIG-ARREST-DILATION': 'Arrest of dilation', 'SIG-HELLP': 'HELLP', 'SIG-CKD-EGFR': 'eGFR under 60',
};

export function signalsLane(e: EncX): Lane | null {
  const sigs = [...e.lanes.signals].sort((a, b) => toMs(a.ts) - toMs(b.ts));
  if (!sigs.length) return null;
  const detail = (s: Signal) => {
    const m = /\((\d+ of \d+)\)|rise of (\d+)|stage (\d)|(\d+(?:\.\d)?)%|of (\d[\d,]* mL)|drop of ([\d.]+ g\/dL)/i.exec(s.label);
    return m ? (m[1] ?? (m[2] ? `+${m[2]}` : m[3] ? `stage ${m[3]}` : m[4] ? `${m[4]}%` : m[5] ?? m[6] ?? '')) : '';
  };
  const label = (s: Signal) => {
    const base = SIG_SHORT[s.rule_id] ?? s.label.split(/[,(]/)[0]!.trim();
    if (/not met/i.test(s.label)) return `${base} not met`;
    const d = detail(s);
    return d ? `${base} ${d}` : base;
  };
  return {
    id: 'signals', group: 'pathb', label: 'Clinical indicators', h: 34, min: 28,
    draw(c) {
      const { g, C, F } = c;
      // Rings closer than 46 px share one label: "SIRS 4 of 4 · SOFA +3 · Kidney injury stage 2"
      const groups: Signal[][] = [];
      for (const s of sigs) {
        const last = groups[groups.length - 1];
        if (last && c.x(toMs(s.ts)) - c.x(toMs(last[last.length - 1]!.ts)) < 46) last.push(s); else groups.push([s]);
      }
      const rh = (c.h - 4) / 2;
      // Two rows of labels; where neither has room, the label before is cut short so the next one reads in full
      const ends = [-Infinity, -Infinity];
      const items: { grp: Signal[]; known: Signal[]; txt: string; row: number; lx: number; maxW: number }[] = [];
      const lastOn: (number | null)[] = [null, null];
      g.font = F.small;
      for (const grp of groups) {
        const known = grp.filter((s) => c.known(toMs(s.ts)));
        const txt = known.map(label).join(' · ');
        const X0 = c.x(toMs(grp[0]!.ts)), X1 = c.x(toMs(grp[grp.length - 1]!.ts));
        const lx = X1 + 10 * c.r + (grp.length - 1) * 2.5;
        const end = txt ? lx + tw(g, txt) : X1 + 6;
        let row = ends.findIndex((x) => X0 - 5 >= x + 10);
        if (row < 0) {
          row = ends[0]! <= ends[1]! ? 0 : 1;
          const prev = lastOn[row];
          if (prev != null) items[prev]!.maxW = Math.min(items[prev]!.maxW, X0 - 14 - items[prev]!.lx);
        }
        ends[row] = end;
        lastOn[row] = items.length;
        items.push({ grp, known, txt, row, lx, maxW: c.x1 - lx - 4 });
      }
      for (const { grp, known, txt: full, row, lx, maxW } of items) {
        g.font = F.small;
        const txt = full && maxW > 28 * c.r ? ellipsize(g, full, maxW) : '';
        const Y = c.top + 2 + row * rh + rh / 2;
        grp.forEach((s, i) => {
          const t = toMs(s.ts), X = c.x(t) + i * 2.5;
          const neg = /not met/i.test(s.label);
          g.globalAlpha = c.known(t) ? 1 : GHOST;
          g.strokeStyle = neg ? C.text2 : C.accent; g.lineWidth = 1.6;
          g.beginPath(); g.arc(X, Y, 4 * c.r, 0, Math.PI * 2); g.stroke(); g.lineWidth = 1;
          g.globalAlpha = 1;
          c.hit({ x0: X - 7, y0: Y - 7, x1: X + 7, y1: Y + 7, kind: 'signal', id: s.signal_id, click: true,
            tip: () => [s.label, ` · ${fmtTime(t)} · ${signalRule(s)}`, ...s.indicators.map((ii) => ` · ${ii.ref.replace(/^\w+:/, '').replace(/@.*$/, '').replace(/_/g, ' ')} ${ii.value}`)] });
        });
        if (txt) {
          knock(c, txt, lx, Y + 4 * c.r, known.every((s) => /not met/i.test(s.label)) ? C.text2 : C.text, F.small);
          if (known.length === 1) c.hit({ x0: lx, y0: Y - 7, x1: lx + tw(g, txt), y1: Y + 7, kind: 'signal', id: known[0]!.signal_id, click: true, tip: () => [known[0]!.label] });
        }
      }
    },
    moments: () => sigs.map((s) => ({ ts: toMs(s.ts), kind: 'signal', id: s.signal_id, text: `Clinical indicator from the structured data: ${s.label}. An indicator starts a question; it never makes a code.`, ring: /not met/i.test(s.label) ? 'text' as const : 'accent' as const })),
  };
}

// Voice: transcripts -----------------------------------------------------------------------------------------------------

export function transcriptLane(e: EncX): Lane | null {
  const ts = e.lanes.transcripts;
  if (!ts.length) return null;
  const keyTurn = (t: Transcript) => turnsOf(t).find((u) => (u.spans ?? []).some((s) => s.finding_ids.length)) ?? null;
  return {
    id: 'transcript', group: 'voice', label: 'Recorded conversation', h: 30, min: 24,
    draw(c) {
      const { g, C, F } = c;
      const lab = new Rows(1, 10);
      for (const t of ts) {
        const a = toMs(t.ts_start), b = toMs(t.ts_end);
        const xa = c.x(a), xb = Math.max(c.x(b), xa + 4);
        const known = c.known(a);
        g.globalAlpha = known ? 1 : GHOST;
        g.fillStyle = C.text2; g.fillRect(xa, c.top + 4, xb - xa, 3);
        // Turns as ticks once the conversation has room
        if (xb - xa > 60) {
          for (const u of turnsOf(t)) {
            const X = c.x(toMs(u.ts));
            if (!c.known(toMs(u.ts))) continue;
            const key = (u.spans ?? []).some((s) => s.finding_ids.length);
            g.fillStyle = key ? C.accent : u.role === 'physician' || u.role === 'clinician' ? C.text2 : C.faint;
            g.fillRect(X, c.top + 8, key ? 2 : 1, key ? 9 : 6);
          }
        }
        g.globalAlpha = 1;
        const k = keyTurn(t);
        if (known) {
          g.font = F.condL; g.fillStyle = C.accent; g.fillText('“', xa, c.top + c.h - 2);
          const q = k ? (k.spans?.find((s) => s.finding_ids.length)?.text ?? k.text) : (t as Transcript & { title?: string }).title ?? '';
          g.font = F.bodyI;
          const room = Math.max(160, (c.x1 - xa) * 0.5);
          const txt = ellipsize(g, k ? `${q}” · ${k.role}` : q, room);
          if (lab.place(xa + 10, tw(g, txt)) >= 0) knock(c, txt, xa + 10, c.top + c.h - 5 * c.r, k ? C.text : C.text2, F.bodyI);
        }
        c.hit({ x0: xa - 4, y0: c.top, x1: Math.max(xb, xa + 200), y1: c.top + c.h, kind: 'transcript', id: t.transcript_id, click: true,
          tip: () => [(t as Transcript & { title?: string }).title ?? 'Conversation', ` · ${fmtTime(a)} to ${fmtTime(b)} · ${t.turns.length} turns`] });
      }
    },
    moments: () => ts.flatMap((t) => {
      const k = keyTurn(t);
      if (!k) return [];
      const s = k.spans?.find((x) => x.finding_ids.length);
      return [{ ts: toMs(k.ts), kind: 'turn', id: t.transcript_id, text: `In the room, ${k.role === 'family' ? 'the family' : k.role === 'patient' ? 'the patient' : 'the physician'} says: “${s?.text ?? k.text}”`, ring: 'accent' as const }];
    }),
  };
}

// Notes: cards pinned where they were signed, a line back to the care they describe ----------------------------------------

interface CardBox { n: Note; x: number; y: number; w: number; h: number; row: number; wrap?: boolean }

export function notesLane(e: EncX, focus: () => string | null): Lane {
  const notes = e.lanes.notes.filter((n) => !(n as Note & { other_encounter?: boolean }).other_encounter);
  // When each note was signed; one signed after the strip ends (a draft signed with today's answer) is drawn at the
  // strip's end, with its own time in its words
  const T = (n: Note) => toMs(n.signed_ts ?? n.service_from);
  const end = toMs(e.now_ts);
  const conflicts = conflictFindings(e);
  // A lead with no words left (a span of blanks) makes no snippet line
  const lead = (n: Note) => { const l = leadSpan(n, focus()); return l && l.text.trim() ? l : null; };
  const prio = (n: Note) => (n.spans.some((s) => s.finding_ids.length) ? 0 : isProvider(n) ? 1 : 2);
  return {
    id: 'notes', group: 'notes', label: 'Pinned where signed', h: notes.length <= 2 ? 58 : 106, min: notes.length <= 2 ? 52 : 95, flex: notes.length <= 2 ? 0 : 0.4,
    draw(c) {
      const { g, C, F } = c;
      const cardW = 172 * c.r, full = 43 * c.r, slim = 31 * c.r, lineY = c.top + c.h - 5;
      const rowsY = [c.top + 1, c.top + 1 + full + 3];
      const fit = rowsY[1]! + full <= lineY + 2 ? 2 : 1;
      // Lag lines first: from the care described to the signature
      for (const n of notes) {
        const a = lagFrom(n), signed = n.signed_ts ? Math.min(T(n), c.T1) : null;
        const b = signed ?? (c.revealing ? Math.max(a, c.tp) : end);
        if (!c.known(a)) continue;
        const xb = c.x(c.revealing && signed && c.tp < signed ? Math.max(a, c.tp) : b);
        const xa = c.x(a);
        g.strokeStyle = signed ? C.text2 : C.accent; g.lineWidth = 1.2;
        if (!signed || (c.revealing && c.tp < signed)) g.setLineDash([3, 3]);
        g.beginPath(); g.moveTo(xa, lineY); g.lineTo(xb, lineY); g.stroke(); g.setLineDash([]); g.lineWidth = 1;
        g.fillStyle = C.text2; g.beginPath(); g.arc(xa, lineY, 2.2 * c.r, 0, Math.PI * 2); g.fill();
      }
      // Cards: notes tied to findings get room first
      const order = [...notes].sort((a, b) => prio(a) - prio(b) || T(a) - T(b));
      const placed: CardBox[] = [];
      const collide = (x: number, w: number, row: number) => placed.some((p) => p.row === row && x < p.x + p.w + 6 && x + w > p.x - 6);
      for (const n of order) {
        const t = Math.min(T(n), c.T1);
        if (!c.known(t) && !(n.signed_ts == null && c.known(toMs(n.service_from)))) continue;
        // A note signed after the strip's end (with today's answer) stands at the edge of what is in view
        const X = c.x(Math.min(t, c.t1));
        if (X < c.x0 - cardW || X > c.x1 + 4) continue;
        const h = lead(n) ? full : slim;
        const w = cardW;
        const x = Math.min(X, c.x1 - w);
        let row = -1;
        for (let r = 0; r < fit; r++) if (!collide(x, w, r)) { row = r; break; }
        if (row < 0) {
          g.fillStyle = C.text2; g.fillRect(Math.round(X) - 1, lineY - 12, 2, 12);
          c.hit({ x0: X - 4, y0: lineY - 14, x1: X + 4, y1: lineY + 4, kind: 'note', id: n.note_id, click: true, tip: () => [`${n.title}`, ` · ${short(n.author)} · ${n.signed_ts ? `signed ${fmtTime(t)}` : 'not signed'}`] });
          continue;
        }
        placed.push({ n, x, y: rowsY[row]!, w, h, row });
      }
      // Widen each card to its words where the row leaves room before the next card
      for (const p of placed) {
        const next = placed.filter((q) => q.row === p.row && q.x > p.x).reduce((a, q) => Math.min(a, q.x), c.x1 + 2);
        const want = cardWidth(g, F, p.n, T(p.n), lead(p.n), cardW, 262 * c.r);
        p.w = Math.max(p.w, Math.min(want, next - 6 - p.x));
        // At the strip's right edge a card grows to the left instead, as far as the card before it allows
        if (p.w < want && next > c.x1) {
          const prev = placed.filter((q) => q !== p && q.row === p.row && q.x < p.x).reduce((a, q) => Math.max(a, q.x + q.w), -Infinity);
          const x = Math.max(Number.isFinite(prev) ? prev + 6 : c.x0, c.x1 - want);
          if (x < p.x) { p.w = c.x1 - x; p.x = x; }
        }
      }
      // A header still too long for its card wraps: the author on one line, the lag under it, where nothing sits below
      const lineH = 13 * c.r;
      g.font = F.bodyM;
      for (const p of placed) {
        if (tw(g, whoLine(p.n, T(p.n))) <= p.w - 14) continue;
        const below = placed.some((q) => q.row > p.row && q.x < p.x + p.w + 6 && q.x + q.w > p.x - 6);
        if (!below && p.y + p.h + lineH <= lineY - 4) { p.wrap = true; p.h += lineH; }
      }
      for (const p of placed.sort((a, b) => a.row - b.row)) {
        const { n, x, y, w, h } = p;
        const t = T(n), X = c.x(Math.min(t, c.T1, c.t1));
        const sel = c.sel === n.note_id;
        const unsigned = !n.signed_ts;
        g.strokeStyle = C.text2;
        g.beginPath(); g.moveTo(Math.round(X) + 0.5, y + h); g.lineTo(Math.round(X) + 0.5, lineY); g.stroke();
        g.fillStyle = C.bg; g.fillRect(x, y, w, h);
        g.strokeStyle = sel ? C.text : unsigned ? C.accent : C.borderStrong; g.lineWidth = sel ? 1.6 : 1;
        if (unsigned) g.setLineDash([4, 3]);
        g.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1); g.setLineDash([]); g.lineWidth = 1;
        g.fillStyle = prio(n) === 0 ? C.blue : C.text2; g.fillRect(x, y, 3, h);
        const lag = n.signed_ts ? t - lagFrom(n) : null;
        g.font = F.mono; g.fillStyle = C.faint;
        g.fillText(ellipsize(g, `${(NOTE_KIND[n.kind] ?? words(n.kind)).toUpperCase()} · ${unsigned ? 'NOT SIGNED' : t > c.T1 ? `SIGNED ${signedDay(t)}` : fmtTime(t)}`, w - 14), x + 9, y + 11.5 * c.r);
        g.font = F.bodyM; g.fillStyle = C.text;
        let ly = y + 24.5 * c.r;
        if (p.wrap && lag != null) {
          g.fillText(ellipsize(g, short(n.author), w - 14), x + 9, ly);
          ly += 13 * c.r;
          g.font = F.small; g.fillStyle = C.text2;
          g.fillText(ellipsize(g, lagWords(n, t), w - 14), x + 9, ly);
        } else g.fillText(ellipsize(g, whoLine(n, t), w - 14), x + 9, ly);
        const ld = lead(n);
        if (ld) {
          g.font = F.bodyI;
          const s = ellipsize(g, ld.text.replace(/\s+/g, ' '), w - 16);
          const tx = x + 9, ty = ly + 13.5 * c.r;
          // Orange only where a finding sets the words against the recording; a pertinent negative reads muted
          const conflict = ld.finding_ids.some((f) => conflicts.has(f));
          g.fillStyle = conflict ? C.accent : ld.assertion === 'absent' ? C.faint : C.blue;
          g.fillRect(tx, ty + 3, tw(g, s), 1.6);
          g.fillStyle = C.text;
          g.fillText(s, tx, ty);
        }
        c.hit({ x0: x, y0: y, x1: x + w, y1: y + h, kind: 'note', id: n.note_id, click: true,
          tip: () => [n.title, ` · ${n.author}`, n.signed_ts ? ` · care from ${fmtTime(toMs(n.service_from))}, signed ${lagWords(n, t, true)}` : ' · not signed yet'] });
      }
    },
    moments: () => notes.filter((n) => n.signed_ts).map((n) => ({
      ts: T(n), kind: 'note', id: n.note_id,
      text: `${n.title} signed by ${n.author}, ${lagWords(n, T(n), true)}.`, ring: 'text' as const,
    })),
  };
}

type Signing = { from_ts?: string; minutes?: number; text?: string };
const signingOf = (n: Note): Signing | null => ((n as Note & { signing?: Signing | null }).signing ?? null);
/** Where a note's signing lag starts: the end of the procedure an operative or anesthesia note describes (the server's
 *  signing record), else the start of the care it describes. */
const lagFrom = (n: Note): number => { const s = signingOf(n); return s?.from_ts ? toMs(s.from_ts) : toMs(n.service_from); };
/** A day after the strip's end, as the card's header says it: "TODAY 6:47 AM" or "15 DEC 6:47 AM". */
const signedDay = (t: number): string => {
  const d = new Date(t), today = wallNow();
  const same = d.getFullYear() === today.getFullYear() && d.getMonth() === today.getMonth() && d.getDate() === today.getDate();
  return `${same ? 'TODAY' : `${d.getDate()} ${d.toLocaleString('en-US', { month: 'short' }).toUpperCase()}`} ${fmtTime(t)}`;
};

/** The lag in one phrasing, from the care the note describes or, for an operation, from the end of the procedure:
 *  "3 h 40 min later", "48 min after the procedure" (long: "… after the care it describes", "… after the procedure ended"). */
const lagWords = (n: Note, t: number, long = false): string => {
  const s = signingOf(n);
  if (s?.from_ts) return `${lagText(s.minutes != null ? s.minutes * 60e3 : t - toMs(s.from_ts))} after the procedure${long ? ' ended' : ''}`;
  return `${lagText(t - toMs(n.service_from))} ${long ? 'after the care it describes' : 'later'}`;
};

/** A note card's header: the author, and how long after the care described the note was signed. */
const whoLine = (n: Note, t: number): string => `${short(n.author)}${n.signed_ts ? `, ${lagWords(n, t)}` : ''}`;

function cardWidth(g: CanvasRenderingContext2D, F: Fonts, n: Note, t: number, lead: { text: string } | null, min: number, max: number): number {
  g.font = F.mono;
  let w = tw(g, `${(NOTE_KIND[n.kind] ?? words(n.kind)).toUpperCase()} · ${n.signed_ts ? fmtTime(t) : 'NOT SIGNED'}`);
  g.font = F.bodyM;
  w = Math.max(w, tw(g, whoLine(n, t)));
  if (lead) { g.font = F.bodyI; w = Math.max(w, Math.min(tw(g, lead.text.replace(/\s+/g, ' ')), max)); }
  return Math.max(min, Math.min(max, w + 20));
}

export const lagText = (ms: number): string => {
  const m = Math.round(ms / 60e3);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
};

// Codes ----------------------------------------------------------------------------------------------------------------

/** Codes that read as one line: the same state and finding (or none), appearing together, with nothing to annotate and
 *  no replacement under them (c2's three symptom codes, c1's principal pair). */
function codeLines(major: CodeRow[], all: CodeRow[]): CodeRow[][] {
  const lone = (r: CodeRow) => r.annots.length > 0 || !!r.replaces || r.badFrom != null || r.group === 'query'
    || (r.status !== 'coded' && r.status !== 'proposed') || all.some((x) => x.replaces === r.code);
  const out: CodeRow[][] = [];
  for (const r of major) {
    const line = out[out.length - 1], p = line?.[0];
    if (p && !lone(r) && !lone(p) && p.status === r.status && p.findingId === r.findingId && p.group === r.group
      && Math.abs(p.from - r.from) <= 15 * 60e3) line!.push(r);
    else out.push([r]);
  }
  return out;
}

export function codesLane(e: EncX, rows: CodeRow[], opts: { recordingNote?: string | null } = {}): Lane {
  const major = rows.filter((r) => !r.minor);
  const lines = codeLines(major, rows);
  const minorDx = rows.filter((r) => r.minor && r.group === 'dx');
  const minorPx = rows.filter((r) => r.minor && r.group === 'px');
  const minorPro = rows.filter((r) => r.minor && r.group === 'pro');
  const chipRows = [minorDx, minorPx, minorPro].filter((x) => x.length);
  const n = Math.max(1, lines.length + chipRows.length + (opts.recordingNote ? 1 : 0));
  const end = toMs(e.discharge_ts ?? e.now_ts);
  const chipName: Record<string, string> = { dx: 'Also coded', px: 'Procedures', pro: 'Professional' };
  const bad = (r: CodeRow) => r.badFrom != null;
  return {
    id: 'codes', group: 'codes', label: 'Codes, from the moment the evidence holds', h: 8 + n * 22, min: 6 + n * 19,
    draw(c) {
      const { g, C, F } = c;
      const rh = Math.min(22 * c.r, (c.h - 4) / n), bh = Math.max(12 * c.r, rh - 5 * c.r);
      const xe = c.x(Math.max(end, c.t1));
      const base = (y: number) => y + bh / 2 + 4.5 * c.r;
      lines.forEach((line, i) => {
        const r0 = line[0]!;
        const y = c.top + 2 + i * rh;
        const from = Math.min(...line.map((r) => r.from));
        if (!c.known(from) && c.revealing) return;
        const xa = c.x(from);
        const badAt = bad(r0) && c.known(r0.badFrom!) ? c.x(r0.badFrom!) : null;
        const xr = c.revealing ? Math.min(xe, Math.max(xa, c.x(c.tp))) : xe;
        const sel = line.some((r) => c.sel === r.id || (r.findingId != null && c.sel === r.findingId));
        // A question answered and signed: no longer waiting, so a hairline to its answer rather than the dashed bar
        const closed = r0.status === 'query' && r0.closed && c.known(r0.closed.ts) ? r0.closed : null;
        // The bar: solid when documented and coded, hatched when proposed, an orange outline once a billed code is wrong
        if (closed) {
          g.strokeStyle = C.text2; g.beginPath(); g.moveTo(xa, y + bh / 2 + 0.5); g.lineTo(xr, y + bh / 2 + 0.5); g.stroke();
          g.fillStyle = C.text2; g.fillRect(Math.min(xr, c.x(closed.ts)) - 1, y + 2, 2, bh - 4);
        } else if (r0.status === 'query') {
          g.setLineDash([3, 3]); g.strokeStyle = C.text2; g.strokeRect(xa + 0.5, y + 0.5, Math.max(4, xr - xa - 1), bh - 1); g.setLineDash([]);
        } else if (r0.status === 'proposed') {
          g.fillStyle = c.H.blue; g.fillRect(xa, y, xr - xa, bh);
          g.strokeStyle = C.blue; g.strokeRect(xa + 0.5, y + 0.5, Math.max(1, xr - xa - 1), bh - 1);
        } else {
          const solidEnd = badAt != null ? Math.min(badAt, xr) : xr;
          g.fillStyle = C.neutral; g.fillRect(xa, y, Math.max(0, solidEnd - xa), bh);
          if (badAt != null && xr > badAt) { g.strokeStyle = C.accent; g.lineWidth = 1.6; g.strokeRect(badAt + 0.8, y + 0.8, xr - badAt - 1.6, bh - 1.6); g.lineWidth = 1; }
        }
        if (sel) { g.strokeStyle = C.text; g.lineWidth = 1.6; g.strokeRect(xa - 1.5, y - 1.5, Math.max(4, xr - xa) + 3, bh + 3); g.lineWidth = 1; }
        // The words: each code with its title and severity, then why a billed code is wrong, on a plate of the panel's
        // colour so the hatching never runs through them
        const wrong = badAt != null;
        const color = r0.status === 'proposed' ? C.blue : wrong ? C.accent : r0.status === 'query' ? C.text2 : C.text;
        const prefix = r0.replaces ? '→ ' : r0.status === 'proposed' ? '+ ' : '';
        type Part = { text: string; font: string; color: string; row: CodeRow | null; gap: number };
        const parts: Part[] = [];
        line.forEach((r, k) => {
          const code = r.code ? `${k ? '' : prefix}${codeText(r.code, r.fam)}` : '';
          if (k) parts.push({ text: '·', font: F.body, color: C.faint, row: null, gap: 7 * c.r });
          if (code) parts.push({ text: code, font: F.mono, color, row: r, gap: k ? 7 * c.r : 0 });
          const label = closed ? `${r.label.replace(/^Question · /, 'Answered · ')}: ${closed.text}` : r.label;
          parts.push({ text: label, font: F.body, color: r.status === 'query' ? C.text2 : r.status === 'coded' && !wrong ? C.text : color, row: r, gap: code ? 7 * c.r : 0 });
          // A CC or MCC that doesn't count beside this principal diagnosis says so, muted
          if (r.cc) parts.push(r.ccNote ? { text: shortExclusion(r.ccNote), font: F.small, color: C.text2, row: r, gap: 7 * c.r }
            : { text: r.cc, font: F.mono, color: r.cc === 'MCC' ? C.accent : C.text2, row: r, gap: 7 * c.r });
        });
        if (wrong && r0.why) parts.push({ text: `· ${r0.why}`, font: F.small, color: C.accent, row: r0, gap: 8 * c.r });
        const widthOf = (x: Part) => { g.font = x.font; return tw(g, x.text); };
        let need = parts.reduce((a, x) => a + x.gap + widthOf(x), 0);
        // A code that appears late in the stay keeps its words on screen, to the left of where it starts; one that
        // starts early keeps them on its bar and shortens them instead
        let lx = Math.max(xa, c.x0) + 6 * c.r;
        const room = c.x1 - 8 - lx;
        if (need > room && lx > c.x0 + (c.x1 - c.x0) * 0.6) lx = Math.max(c.x0 + 6, c.x1 - 8 - need);
        // Too long even so: the last words give way first (the reason, then the last title)
        for (let k = parts.length - 1; need > c.x1 - 8 - lx && k >= 0; k--) {
          const x = parts[k]!;
          if (x.font === F.mono || x.text === '·') continue;
          const w = widthOf(x), keep = Math.max(0, w - (need - (c.x1 - 8 - lx)));
          g.font = x.font;
          x.text = ellipsize(g, x.text, keep);
          need -= w - widthOf(x);
        }
        const plain = r0.status === 'coded' && !wrong;
        if (!plain) { g.fillStyle = C.bg; g.fillRect(lx - 4 * c.r, y + 1, need + 8 * c.r, bh - 2); }
        let x = lx;
        const spans = new Map<CodeRow, [number, number]>();
        for (const pt of parts) {
          x += pt.gap;
          if (!pt.text) continue;
          g.font = pt.font; g.fillStyle = pt.color;
          g.fillText(pt.text, x, base(y));
          const w = tw(g, pt.text);
          if (pt.row) { const sp = spans.get(pt.row); spans.set(pt.row, [sp ? sp[0] : x, x + w]); }
          x += w;
        }
        // Annotations (present on admission, sequencing) where they happen, after the words; those with no room left
        // become a count that names them on hover
        let annX = x + 12 * c.r;
        g.font = F.mono;
        const anns = r0.annots.filter((a) => c.known(a.ts));
        for (let k = 0; k < anns.length; k++) {
          const a = anns[k]!;
          const w = tw(g, a.text) + 12 * c.r;
          const ax = Math.max(c.x(a.ts), annX);
          if (ax + w > c.x1 - 4) {
            const rest = anns.slice(k), more = `+${rest.length}`, mw = tw(g, more) + 10 * c.r;
            if (annX + mw <= c.x1 - 2) {
              g.fillStyle = C.accent; g.fillText(more, annX + 5 * c.r, base(y));
              c.hit({ x0: annX, y0: y, x1: annX + mw, y1: y + bh, kind: 'code', id: r0.id, click: true, tip: () => [rest.map((z) => `${z.text} · ${fmtTime(z.ts)}`).join('; ')] });
            }
            break;
          }
          annX = ax + w + 6;
          g.fillStyle = C.bg; g.fillRect(ax, y, w, bh);
          g.strokeStyle = C.accent; g.strokeRect(ax + 0.5, y + 0.5, w - 1, bh - 1);
          g.fillStyle = C.accent; g.fillText(a.text, ax + 6 * c.r, base(y));
          c.hit({ x0: ax, y0: y, x1: ax + w, y1: y + bh, kind: 'code', id: r0.id, click: true, tip: () => [a.text, ` · ${fmtTime(a.ts)}`] });
        }
        const tipOf = (r: CodeRow) => () => [r.code ? `${codeText(r.code, r.fam)} ${r.full ?? r.label}` : r.label, ` · from ${fmtTime(r.from)}`, r.ccNote ? ` · ${r.ccNote}` : '',
          r.status === 'proposed' ? ' · proposed' : bad(r) ? ` · billed: ${r.why || 'wrong for this stay'}` : r.status === 'query' ? ' · waits for a provider' : ' · documented and coded'];
        // Each code is its own target; one alone also answers on its whole bar
        if (line.length === 1) {
          c.hit({ x0: Math.max(xa, c.x0), y0: y, x1: Math.max(xr, x), y1: y + bh, kind: 'code', id: r0.id, click: true, tip: tipOf(r0) });
        } else {
          for (const r of line) {
            const sp = spans.get(r);
            if (sp) c.hit({ x0: sp[0] - 3, y0: y, x1: sp[1] + 3, y1: y + bh, kind: 'code', id: r.id, click: true, tip: tipOf(r) });
          }
          c.hit({ x0: Math.max(xa, c.x0), y0: y, x1: xr, y1: y + bh, kind: 'code', id: r0.id, click: true, tip: tipOf(r0) });
        }
      });
      chipRows.forEach((group, k) => {
        const y = c.top + 2 + (lines.length + k) * rh;
        g.font = F.mono;
        const lead = chipName[group[0]!.group] ?? '';
        let minX = c.x0 + 4;
        if (lead) { g.fillStyle = C.faint; g.fillText(lead.toUpperCase(), minX, base(y)); minX += tw(g, lead.toUpperCase()) + 12; }
        const chips = [...group].sort((a, b) => a.from - b.from).filter((r) => c.known(r.from));
        // A procedure chip carries its short name ("Cesarean") when the whole row fits with them, else its code alone
        const named = (r: CodeRow) => (r.full && r.label ? `${codeText(r.code, r.fam)} ${r.label}` : codeText(r.code, r.fam));
        const widthOf = (txt: string) => { g.font = txt.includes(' ') ? F.small : F.mono; return tw(g, txt) + 12 * c.r; };
        let probe = minX, withNames = true;
        for (const r of chips) { probe = Math.max(c.x(r.from), probe) + widthOf(named(r)) + 5; if (probe > c.x1) { withNames = false; break; } }
        for (const r of chips) {
          const code = codeText(r.code, r.fam);
          const txt = withNames ? named(r) : code;
          const w = widthOf(txt);
          const x = Math.max(c.x(r.from), minX);
          if (x + w > c.x1) break;
          g.fillStyle = C.neutral; g.fillRect(x, y, w, bh);
          g.font = F.mono; g.fillStyle = C.text; g.fillText(code, x + 6 * c.r, base(y));
          if (txt !== code) { const cw = tw(g, code); g.font = F.small; g.fillStyle = C.text2; g.fillText(txt.slice(code.length + 1), x + 6 * c.r + cw + 5 * c.r, base(y)); }
          c.hit({ x0: x, y0: y, x1: x + w, y1: y + bh, kind: 'code', id: r.id, click: true, tip: () => [`${code} ${r.full ?? r.label}`, ` · from ${fmtTime(r.from)} · documented and coded`] });
          minX = x + w + 5;
        }
        g.font = F.mono;
      });
      if (opts.recordingNote) {
        const y = c.top + 2 + (lines.length + chipRows.length) * rh;
        g.font = F.small;
        knock(c, ellipsize(g, opts.recordingNote, c.x1 - c.x0 - 12), c.x0 + 6, base(y), C.text2, F.small);
      }
    },
    moments: () => rows.flatMap((r) => {
      const out: Moment[] = [];
      const code = r.code ? `${codeText(r.code, r.fam)} ${r.label}` : r.label;
      if (r.status === 'proposed') out.push({ ts: r.from, kind: 'code', id: r.id, text: r.replaces ? `${codeText(r.code, r.fam)} replaces ${codeText(r.replaces, r.fam)}: ${r.label}.` : `${code}: the evidence holds here, and the claim leaves it out.`, ring: 'blue' });
      if (r.status === 'query') out.push({ ts: r.from, kind: 'code', id: r.id, text: `Indicators without a provider statement: ${r.label.replace('Question · ', 'a question about the ')}.`, ring: 'text' });
      if (r.badFrom != null && r.billed) out.push({ ts: r.badFrom, kind: 'code', id: r.id, text: `${code} is on the claim: ${r.why || 'wrong for this stay'}.`, ring: 'accent' });
      for (const a of r.annots) out.push({ ts: a.ts, kind: 'code', id: r.id, text: `${codeText(r.code, r.fam)}: ${a.text}.`, ring: 'accent' });
      return out;
    }),
  };
}

// The lanes for each kind of stay ---------------------------------------------------------------------------------------

// A newborn's vital signs against neonatal ranges (display ranges): the adult SIRS bands would mark every reading
const NEONATAL: Record<string, VitalSeries['bands']> = {
  hr: [{ from: 160, to: null, kind: 'high', label: 'Over 160, a newborn range' }, { from: null, to: 100, kind: 'low', label: 'Under 100, a newborn range' }],
  rr: [{ from: 60, to: null, kind: 'high', label: 'Over 60, a newborn range' }],
  temp_c: [{ from: 37.5, to: null, kind: 'high', label: 'Over 37.5, a newborn range' }, { from: null, to: 36.5, kind: 'low', label: 'Under 36.5, a newborn range' }],
};

export function lanesFor(e: EncounterDetail, rows: CodeRow[], focus: () => string | null): Lane[] {
  const x = X(e);
  const v = (m: string) => {
    const s = x.lanes.vitals.find((y) => y.measure === m && y.points.some((p) => p.value != null));
    return s && x.template === 'newborn' && NEONATAL[m] ? { ...s, bands: NEONATAL[m]! } : s;
  };
  const lab = (t: string) => x.lanes.labs.find((s) => s.test === t && s.points.some((p) => p.value != null));
  const out: (Lane | null | undefined)[] = [adtLane(x)];
  const vit = (m: string, label: string, o: Parameters<typeof vitalLane>[1] = {}) => { const s = v(m); return s ? vitalLane(s, { ...o, label }) : null; };
  const labL = (t: string, o: Parameters<typeof labLane>[1] = {}) => { const s = lab(t); return s ? labLane(s, o) : null; };
  const o2 = x.lanes.vitals.find((s) => s.measure === 'o2_device');
  const tpl = x.template;
  if (tpl === 'sepsis' || tpl === 'respiratory') {
    out.push(vit('temp_c', 'Temperature'), vit('hr', 'Heart rate'), vit('map', 'MAP'), vit('rr', 'Respiratory rate'), vit('spo2', 'SpO₂', { o2 }),
      vit('gcs', 'GCS', { cam: x.lanes.vitals.find((s) => s.measure === 'cam_icu') }), sofaLane(x),
      labL('lactate'), labL('creatinine'), labL('wbc'), culturesLane(x));
  } else if (tpl === 'heart_failure') {
    out.push(vit('weight_kg', 'Weight'), vit('sbp', 'Systolic'), vit('hr', 'Heart rate'), vit('spo2', 'SpO₂', { o2 }), labL('bnp'), labL('creatinine'), labL('sodium'), labL('potassium'));
  } else if (tpl === 'surgery') {
    out.push(...[vit('hr', 'Heart rate'), vit('map', 'MAP'), vit('spo2', 'SpO₂', { o2 })].map((l) => (l ? { ...l, flex: 0.15 } : l)));
  } else if (tpl === 'emergency') {
    out.push(vit('spo2', 'SpO₂', { o2 }), vit('temp_c', 'Temperature'), vit('hr', 'Heart rate'), vit('rr', 'Respiratory rate'), labL('wbc'), labL('lactate'), culturesLane(x));
  } else if (tpl === 'births') {
    const rbc = x.lanes.meds.find((m) => m.group === 'blood');
    // The labor days are what the 2027 codes bill by: shown when the stay is repriced under them
    const cpt27 = x.versions.mode === 'reprice' && x.pro_claim?.year === 'CY2027';
    out.push(laborLane(x), cpt27 ? laborDaysLane(x) : null, fhrLane(x), bpLane(x), qblLane(x),
      labL('hgb', { drop: true, transfusion: rbc ? toMs(rbc.ts) : null }));
  } else if (tpl === 'newborn') {
    out.push(vit('hr', 'Heart rate'), vit('rr', 'Respiratory rate'), vit('temp_c', 'Temperature'), labL('bilirubin'));
  } else if (tpl === 'clinic') {
    out.push(labL('egfr'));
  } else {
    out.push(vit('hr', 'Heart rate'), vit('sbp', 'Systolic'), vit('temp_c', 'Temperature'), vit('spo2', 'SpO₂', { o2 }));
  }
  const meds = medsLane(x, { orders: true });
  out.push(meds, orLane(x, rows), mdmLane(x), meds ? null : ordersLane(x), signalsLane(x), transcriptLane(x), notesLane(x, focus));
  const recording = tpl === 'clinic' && x.lanes.transcripts.length ? 'From the recording: no code. A patient\'s words start a question to the physician; they never become a code.' : null;
  out.push(codesLane(x, rows, { recordingNote: recording }));
  return out.filter((l): l is Lane => !!l);
}
