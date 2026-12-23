// The deployment gap: what is in effect, or takes effect within 30 days, and isn't ready here. A band above the lanes of
// #/changes and #/rules, on the same time axis. Changes already in effect whose readiness steps aren't all done are a
// solid orange stretch from their effective dates to today; changes taking effect within 30 days with steps still open
// are hatched from today to their dates; a release deployed after it took effect (the registry's own record, like the
// FY2027 weights correction) is a closed lag from its effective date to the day it reached this system. Each group of a
// date is marked where it starts; hovering names its changes, pressing opens them.

import { clamp, fmtDate, fonts, h, toMs, type AxisFrame } from '../../kit';
import { DAY, READINESS, type Change } from './model';
import { fromServer, nextWindow, stepsDone, windowOf, type ReadinessWindow, type ServerWindow } from './readiness';

export interface LagGroup { eff: number; pub: number | null; items: Change[]; done: number; total: number; overdue: boolean }
export interface ClosedLag { key: string; label: string; pub: number | null; eff: number; dep: number; versions: string[]; labels: string[] }
export interface Gap {
  overdue: LagGroup[]; due: LagGroup[]; closed: ClosedLag[]; today: number; until: number;
  /** The windows the band's words count: the next 30 days (every change taking effect), and what is already in effect. */
  next: ReadinessWindow | null; inEffect: ReadinessWindow | null;
}

/** A version as the registry gives it: its dates on both clocks and its local deployment. */
export interface VersionDates {
  version_id: string; label?: string; family?: string; published_on?: string | null; valid_from?: string | null;
  deployed_on?: string | null; local?: { deployed_on?: string | null } | null;
}

const day = (iso: string | null | undefined): number | null => {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number) as [number, number, number];
  return new Date(y, m - 1, d).getTime();
};
const FAMILY_WORD: Record<string, string> = { msdrg_weights: 'DRG weights', pricing_ipps: 'IPPS rates' };

/** The registry's deployments that came after the version took effect, one lag per window (weights and rates of one
 *  release deploy together). */
export function closedLags(versions: VersionDates[]): ClosedLag[] {
  const by = new Map<string, ClosedLag>();
  for (const v of versions) {
    const eff = day(v.valid_from), dep = day(v.local?.deployed_on ?? v.deployed_on);
    if (eff == null || dep == null || dep <= eff) continue;
    const key = `${eff}:${dep}`;
    const word = FAMILY_WORD[v.family ?? ''] ?? v.label ?? v.version_id;
    const was = by.get(key);
    if (was) {
      was.versions.push(v.version_id);
      if (v.label && !was.labels.includes(v.label)) was.labels.push(v.label);
      if (!was.label.includes(word)) was.label = `${was.label} and ${word}`;
      continue;
    }
    by.set(key, { key, label: word, pub: day(v.published_on), eff, dep, versions: [v.version_id], labels: v.label ? [v.label] : [v.version_id] });
  }
  return [...by.values()].sort((a, b) => a.eff - b.eff);
}

/** A change is ready here when its four readiness steps are done, or when its release was deployed here by today (the
 *  change watch's `deployed_on`, from the registry). The band counts two windows: the next `days` days and what is
 *  already in effect, the change watch's own when it serves them (`server`), else counted here by the same rule. */
export function gapOf(changes: Change[], closed: ClosedLag[], today: number, from: number, days = 30,
  server?: ServerWindow[] | null): Gap {
  const until = today + days * DAY;
  const deployed = new Set(closed.flatMap((c) => c.versions.map((v) => v.toLowerCase())));
  const isDeployed = (c: Change) => {
    const on = (c as { deployed_on?: string | null }).deployed_on;
    if (on !== undefined) return !!on && toMs(on.slice(0, 10)) <= today;
    // An older snapshot without deployed_on: the release's id in the item's own words
    const im = c.impact as { params?: { to_version?: string } } | null;
    const ids = [im?.params?.to_version, ...(`${c.item_id} ${c.title}`.match(/CMS-\d{4}-(?:FR|CN)\d*/gi) ?? [])];
    return ids.some((x) => !!x && deployed.has(x.toLowerCase().replace(/(cn)\d+$/, '$1')));
  };
  const ready = (c: Change) => isDeployed(c) || stepsDone(c) === READINESS.length;
  const byId = new Map(changes.map((c) => [c.item_id, c]));
  const sw = (key: string) => server?.find((w) => w.key === key);
  const next = sw(`next${days}`) ? fromServer(sw(`next${days}`)!, byId) : nextWindow(changes, today, days, ready);
  const inEffect = sw('in_effect') ? fromServer(sw('in_effect')!, byId)
    : windowOf(changes, 'in_effect', 'In effect, last 6 months', from, today - 1, { ready });
  const groups = new Map<number, LagGroup>();
  for (const c of [...inEffect.notReady, ...next.notReady]) {
    const g = groups.get(c.at!) ?? { eff: c.at!, pub: null, items: [], done: 0, total: 0, overdue: c.at! < today };
    g.items.push(c);
    g.done += stepsDone(c);
    g.total += READINESS.length;
    if (c.pub != null) g.pub = g.pub == null ? c.pub : Math.min(g.pub, c.pub);
    groups.set(c.at!, g);
  }
  const all = [...groups.values()].sort((a, b) => a.eff - b.eff);
  return { overdue: all.filter((g) => g.overdue), due: all.filter((g) => !g.overdue), closed, today, until, next, inEffect };
}

export type GapHit = { kind: 'overdue' | 'due'; group: LagGroup; all: LagGroup[] } | { kind: 'closed'; lag: ClosedLag };

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** The band itself: drawn into a time axis layer, hit-tested by its host. */
export class GapBand {
  gap: Gap = { overdue: [], due: [], closed: [], today: 0, until: 0, next: null, inEffect: null };
  /** Its height in CSS pixels at the reference size (scaled with the type). */
  readonly height = 48;
  private hits: { x: number; y: number; w: number; h: number; hit: GapHit }[] = [];
  private labelEl = h('div', { class: 'gap-lab' });

  set(gap: Gap): void {
    this.gap = gap;
    const n = gap.inEffect?.notReadyN ?? 0;
    const w = gap.next;
    const days = Math.round((gap.until - gap.today) / DAY);
    const m = w?.n ?? 0, open = w?.notReadyN ?? 0;
    this.labelEl.replaceChildren(h('span', { class: 'nm' }, 'Not ready here'),
      h('span', { class: 'ct' }, `${n} in effect`),
      h('span', { class: 'ct' }, `${m} due in ${days} days${open < m ? `, ${open} open` : ''}`));
    this.labelEl.title = `${gap.inEffect?.label ?? 'In effect'}: ${n} not ready. ${w?.label ?? `Next ${days} days`} (to ${fmtDate(gap.until)}): ${m} ${m === 1 ? 'change' : 'changes'}${w ? `, ${w.done} of ${w.total} steps done` : ''}.${w?.scope ? ` ${w.scope}` : ''}`;
  }

  /** The band's name and counts, for the host's lane-label column. */
  get label(): HTMLElement { return this.labelEl; }

  draw(f: AxisFrame, y: number, hh: number): void {
    const { g, colors: C } = f;
    const s = fonts().scale;
    const { overdue, due, closed, today } = this.gap;
    this.hits = [];
    g.strokeStyle = C.border;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(f.x0, Math.round(y + hh) - 0.5);
    g.lineTo(f.x1, Math.round(y + hh) - 0.5);
    g.stroke();
    const xT = f.x(today);
    const rowA = Math.round(y + 7 * s), hA = Math.round(15 * s);
    const rowB = rowA + hA + Math.round(6 * s), hB = Math.round(9 * s);
    // What each row's words and bars already cover, so a label never runs into another on its row
    const taken: [number, number, number][] = [];
    const label = (txt: string, x: number, yb: number, align: 'left' | 'right', color: string) => {
      g.font = f.font.label;
      const tw = g.measureText(txt).width;
      const x0 = align === 'left' ? x : x - tw;
      if (x0 < f.x0 + 2 || x0 + tw > f.x1 - 2 || taken.some(([a, b, r]) => r === yb && x0 < b && x0 + tw > a)) return false;
      g.fillStyle = C.panel;
      g.fillRect(x0 - 3, yb - 10 * s, tw + 6, 13 * s);
      g.fillStyle = color;
      g.fillText(txt, x0, yb);
      taken.push([x0 - 6, x0 + tw + 6, yb]);
      return true;
    };
    const yA = rowA + hA / 2 + 4 * s, yB = rowB + hB / 2 + 4 * s;

    // In effect and not ready: solid orange from the oldest effective date to today, a notch where each date's group starts.
    if (overdue.length) {
      const xa = clamp(f.x(overdue[0]!.eff), f.x0, f.x1), xb = clamp(xT, f.x0, f.x1);
      if (xb - xa > 1) {
        g.fillStyle = C.accent;
        g.fillRect(xa, rowA, xb - xa, hA);
        g.fillStyle = C.panel;
        for (const gr of overdue.slice(1)) { const x = f.x(gr.eff); if (x > xa + 2 && x < xb - 2) g.fillRect(Math.round(x), rowA, 1, hA); }
        for (let i = 0; i < overdue.length; i++) {
          const a = clamp(f.x(overdue[i]!.eff), f.x0, f.x1), b = i + 1 < overdue.length ? clamp(f.x(overdue[i + 1]!.eff), f.x0, f.x1) : xb;
          if (b > a) this.hits.push({ x: a, y: rowA, w: b - a, h: hA, hit: { kind: 'overdue', group: overdue[i]!, all: overdue } });
        }
        const n = this.gap.inEffect?.notReadyN ?? overdue.reduce((a, gr) => a + gr.items.length, 0);
        const txt = `${plural(n, 'change')} in effect, not ready here`;
        g.font = f.font.label;
        const tw = g.measureText(txt).width;
        if (xb - xa > tw + 14) {
          // Solid behind the words, so the notches don't cut through them
          g.fillStyle = C.accent;
          g.fillRect(xa + 3, rowA, tw + 8, hA);
          g.fillStyle = C.bg;
          g.fillText(txt, xa + 7, yA);
        } else label(txt, xa - 8, yA, 'right', C.accent);
        taken.push([xa, xb, yA]);
      }
    }

    // Due within the window with steps still open: hatched from today to each date, a tick at each date.
    if (due.length) {
      const last = due[due.length - 1]!;
      const xa = clamp(xT, f.x0, f.x1), xb = clamp(f.x(last.eff + DAY), f.x0, f.x1);
      if (xb - xa > 1) {
        g.fillStyle = f.hatch.accent;
        g.fillRect(xa, rowA, xb - xa, hA);
        g.strokeStyle = C.accent;
        g.lineWidth = 1;
        g.strokeRect(Math.round(xa) + 0.5, rowA + 0.5, Math.max(1, Math.round(xb - xa) - 1), hA - 1);
        g.fillStyle = C.accent;
        for (const gr of due) { const x = f.x(gr.eff); if (x >= xa && x <= xb) g.fillRect(Math.round(x) - 1, rowA - 3 * s, 2, hA + 3 * s); }
        let a = xa;
        for (const gr of due) {
          const b = clamp(f.x(gr.eff + DAY), f.x0, f.x1);
          if (b > a) this.hits.push({ x: a, y: rowA, w: b - a, h: hA, hit: { kind: 'due', group: gr, all: due } });
          a = b;
        }
        // The window's words, named: every change taking effect in it, and its steps (the same count as anywhere else)
        const w = this.gap.next;
        const days = Math.round((this.gap.until - this.gap.today) / DAY);
        const name = w?.label ?? `Next ${days} days`;
        const n = w?.n ?? due.reduce((s2, gr) => s2 + gr.items.length, 0);
        const done = w?.done ?? due.reduce((s2, gr) => s2 + gr.done, 0), total = w?.total ?? due.reduce((s2, gr) => s2 + gr.total, 0);
        const open = w && w.notReadyN < n ? `, ${w.notReadyN} not ready` : '';
        taken.push([xa, xb, yA]);
        const long = `${name}: ${plural(n, 'change')}${open} · ${done} of ${total} steps done`;
        const brief = `${name}: ${plural(n, 'change')} · ${done} of ${total} steps`;
        if (!label(long, xb + 8, yA, 'left', C.accent) && !label(brief, xb + 8, yA, 'left', C.accent)) {
          // No room after the hatch: inside it, on a knockout
          g.font = f.font.label;
          const tw = g.measureText(brief).width;
          if (xb - xa > tw + 24) {
            const x0 = xa + 10;
            g.fillStyle = C.panel;
            g.fillRect(x0 - 4, rowA + 1, tw + 8, hA - 2);
            g.fillStyle = C.accent;
            g.fillText(brief, x0, yA);
          }
        }
      }
    }

    // Closed lags: in effect before they reached this system.
    for (const lag of closed) {
      const xa = f.x(lag.eff), xb = f.x(lag.dep);
      if (xb < f.x0 || xa > f.x1) continue;
      const a = clamp(xa, f.x0, f.x1), b = clamp(xb, f.x0, f.x1);
      g.fillStyle = C.accent;
      g.globalAlpha = 0.85;
      g.fillRect(a, rowB, Math.max(2, b - a), hB);
      g.globalAlpha = 1;
      g.fillStyle = C.blue;
      if (xb >= f.x0 && xb <= f.x1) g.fillRect(Math.round(xb) - 3, rowB - 1, 6, hB + 2);
      this.hits.push({ x: a - 3, y: rowB - 3, w: Math.max(8, b - a + 6), h: hB + 6, hit: { kind: 'closed', lag } });
      const late = Math.round((lag.dep - lag.eff) / DAY);
      label(`${lag.label} deployed ${plural(late, 'day')} late`, b + 8, yB, 'left', C.text2)
        || label(`${plural(late, 'day')} late`, b + 8, yB, 'left', C.text2);
    }
  }

  /** Where a kind of mark was last drawn (canvas pixels), for a demo's ring. */
  spot(kind: GapHit['kind']): { x: number; y: number; w: number; h: number } | null {
    const r = this.hits.find((x) => x.hit.kind === kind);
    return r ? { x: r.x, y: r.y, w: r.w, h: r.h } : null;
  }

  hitAt(x: number, y: number): GapHit | null {
    for (const r of this.hits) if (x >= r.x && x <= r.x + r.w && y >= r.y - 2 && y <= r.y + r.h + 2) return r.hit;
    return null;
  }

  tip(hit: GapHit): HTMLElement {
    if (hit.kind === 'closed') {
      const l = hit.lag;
      return h('div', null, h('span', { class: 'h' }, `${l.label}: ${Math.round((l.dep - l.eff) / DAY)} days in effect before deployment`),
        h('div', null, `${l.pub != null ? `Published ${fmtDate(l.pub)}, ` : ''}in effect ${fmtDate(l.eff)}, deployed here ${fmtDate(l.dep)} (Simulated)`),
        h('div', { class: 'faint' }, `${l.labels.join(', ')} · press for the story`));
    }
    const gr = hit.group;
    const d = Math.round((gr.eff - this.gap.today) / DAY);
    return h('div', null,
      h('span', { class: 'h' }, `${fmtDate(gr.eff)}: ${plural(gr.items.length, 'change')} not ready, ${hit.kind === 'overdue' ? `in effect ${-d} days` : `taking effect in ${d} days`}`),
      gr.items.slice(0, 5).map((c) => h('div', null, c.title)),
      gr.items.length > 5 ? h('div', { class: 'faint' }, `and ${gr.items.length - 5} more`) : null,
      h('div', { class: 'faint' }, `${gr.done} of ${gr.total} readiness steps done · press to open the day`));
  }
}
