// #/changes: the change horizon. Six months back to twelve ahead on the kit's time axis, a lane per publisher family,
// each change at its effective date with a stem back to its publication. The source health column beside it updates
// live from the event stream; "Check now" runs the due checks (POST /api/changes/check) and their results arrive as
// 'source' and 'change' events. When the stream is down the view polls, and it reloads after a reconnect. Every figure
// is the app server's: live calls never fall back to fixture data. Without a server the view shows snapshot.json (the
// same routes' answers, written by rules/make_data.py) and simulates the check on this screen, and says so.

import './changes.css';
import { api, type CwItem, type CwSource, type Rule } from '../../api';
import {
  append, button, clamp, fmtDate, fmtDateLong, fmtTime, h, legend, liveTag, popover, ringOnce, seg, sourceTag, step, tag,
  wallNow, wallOf, type HeadlinePart, type Step,
} from '../../kit';
import type { RailContent } from '../../shell/rail';
import { defineView } from '../types';
import { changePanel, datePanel, days, type DetailHooks, type Extra } from './detail';
import { closedLags, GapBand, gapOf, type GapHit, type VersionDates } from './gap';
import { Horizon } from './horizon';
import {
  AFFECTS, AFFECTS_SHORT, changeEvent, counts, DAY, dayKey, exposureOf, emptyFilters, filtering, HELD_BACK, instant, LANE_LABEL, plain, lineItems, maternityCount, MODULES, nyStamp, passes,
  READINESS, readinessOf, ruleChanges, shown, startOfDay, toChange, toSource, within, type Change, type Filters, type Source,
} from './model';
import { fitRail } from './railfit';
import { dayWindow, fromServer, serverWindows, stepsLine, type ReadinessWindow, type ServerWindow } from './readiness';
import { SourcesColumn, statusOf, until } from './sources';
import { viewSnapshot } from '../snapshots';

/** With snapshot data, the simulated check "finds" this real Blue Cross NC bulletin (held back from the first list). */

interface Snapshot { changes: { items: CwItem[] }; sources: { sources: CwSource[] } }
let snapP: Promise<Snapshot> | null = null;
const snapshot = (): Promise<Snapshot> => (snapP ??= viewSnapshot('changes/snapshot').then((m) => m as Snapshot));

/** GET from the app server, never falling back to fixture data. */
async function liveJson<T>(path: string): Promise<T> {
  const r = await fetch(new URL(path, api.state.base).href, { headers: { accept: 'application/json' } });
  if (!r.ok || r.headers.get('x-ccc-offline')) throw new Error(`${path.split('?')[0]} answered ${r.status}`);
  return (await r.json()) as T;
}

const loadSources = async (live: boolean): Promise<CwSource[]> =>
  (live ? (await liveJson<{ sources?: CwSource[] }>('changes/sources')).sources : (await snapshot()).sources.sources) ?? [];
/** The changes, and with the app server up, the change watch's readiness windows (`readiness_windows`). */
let lastWindows: ServerWindow[] | null = null;
const loadChanges = async (live: boolean): Promise<CwItem[]> => {
  if (!live) return (await snapshot()).changes.items ?? [];
  const r = await liveJson<{ items?: CwItem[]; readiness_windows?: ServerWindow[] }>('changes');
  lastWindows = serverWindows(r);
  return r.items ?? [];
};
const loadVersions = async (live: boolean): Promise<VersionDates[]> => {
  if (live) return (await liveJson<{ versions?: VersionDates[] }>('versions')).versions ?? [];
  const snap = await viewSnapshot('rules/registry') as { versions: { versions: VersionDates[] } };
  return snap.versions.versions;
};

/** Brick thickness from exposure, against the largest on the horizon: dollars (billed and projected) on a square-root
 *  scale take a brick from 1 to 3; volume in scope alone, when the engines priced nothing, counts for less (up to 1.8),
 *  so a bulletin that shares a large scope but moves little money doesn't read as heavy. */
function exposureWeights(all: Change[]): (c: Change) => number {
  const ex = all.filter((c) => c.family !== 'internal').map(exposureOf);
  const maxD = Math.max(1, ...ex.map((e) => e.dollars)), maxV = Math.max(1, ...ex.map((e) => e.volume));
  return (c) => {
    if (c.family === 'internal') return 1;
    const e = exposureOf(c);
    if (!e.dollars && !e.volume) return 1;
    const d = e.dollars ? 1 + 2 * Math.sqrt(e.dollars / maxD) : 1;
    const v = e.volume ? 1 + 0.8 * Math.sqrt(e.volume / maxV) : 1;
    return Math.min(3, Math.max(d, v));
  };
}

const loadRules = async (live: boolean): Promise<Rule[]> => {
  if (live) return (await liveJson<{ rules?: Rule[] }>('rules')).rules ?? [];
  const snap = await viewSnapshot('rules/registry') as { rules: { rules: Rule[] } };
  return snap.rules.rules;
};

/** A weights correction's accounts and dollars as the rules registry computes them now (GET /api/rules/impact, the same
 *  ccc.reconcile.impact.release_correction the change watch's calculator calls). The change watch keeps a stored copy,
 *  recounted only after a logged build step, so a later repricing can leave it behind; the rules view and this view then
 *  show the same figure. */
type Fresh = { count: number; amount: number; basis?: string };
const freshByVersion = new Map<string, Promise<Fresh | null>>();
function freshCorrection(live: boolean, version: string): Promise<Fresh | null> {
  let p = freshByVersion.get(version);
  if (!p) {
    p = (live
      ? liveJson<Record<string, unknown>>(`rules/impact?version_id=${encodeURIComponent(version)}`)
      : viewSnapshot('rules/correction').then((m) => (m as { impact: Record<string, unknown> }).impact))
      .then((r) => (r && r.available !== false && typeof r.count === 'number' && (live || r.version_id === version)
        ? { count: r.count, amount: Number(r.amount ?? 0), basis: typeof r.basis === 'string' ? r.basis : undefined } : null))
      .catch(() => null);
    freshByVersion.set(version, p);
  }
  return p;
}
const correctionVersion = (i: { impact?: unknown }): string | null => {
  const im = i.impact as { calc?: string; params?: { to_version?: string } } | null | undefined;
  return im?.calc === 'drg_weight_change' ? im.params?.to_version ?? 'CMS-1849-CN' : null;
};
async function withFreshCorrection<T extends { impact?: unknown }>(live: boolean, item: T): Promise<T> {
  const v = correctionVersion(item);
  if (!v) return item;
  const f = await freshCorrection(live, v);
  if (!f) return item;
  const im = item.impact as Record<string, unknown>;
  return { ...item, impact: { ...im, counts: { ...((im.counts as Record<string, unknown>) ?? {}), accounts: f.count }, dollars: f.amount, basis: im.basis ?? f.basis } };
}

const toDay = (iso: string): number => {
  const [y, m, d] = iso.split('-').map(Number) as [number, number, number];
  return new Date(y, m - 1, d).getTime();
};

async function send(method: 'POST' | 'PATCH', path: string, body: unknown): Promise<Record<string, unknown>> {
  const r = await fetch(new URL(path, api.state.base).href, {
    method, headers: { accept: 'application/json', 'content-type': 'application/json' }, body: JSON.stringify(body),
  });
  const out = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (!r.ok && r.status !== 409) throw new Error(String(out.message ?? `${r.status} ${r.statusText}`));
  return out;
}

const short = (t: number) => fmtDate(t).replace(/ \d{4}$/, '');

/** The newest check among the sources, as an instant. */
const lastChecked = (srcs: Source[]): number | null => {
  const ts = srcs.map((s) => instant(s.last_checked_ts)).filter((x): x is number => x != null);
  return ts.length ? Math.max(...ts) : null;
};

export default defineView({
  id: 'changes',
  title: 'Changes',
  async mount(ctx) {
    const { shell } = ctx;
    const live = api.state.mode === 'live';
    const now = wallNow().getTime();  // the horizon's today, in the frame of its calendar dates
    const today = startOfDay(now);
    const domain: [number, number] = [today - 183 * DAY, today + 366 * DAY];
    const autoplay = new URLSearchParams(location.search).has('autoplay');

    // Data -------------------------------------------------------------------------------------------------------------
    const [rawSources, rawItems, rawRules, versions] = await Promise.all([
      loadSources(live).catch(() => [] as CwSource[]),
      loadChanges(live).catch(() => [] as CwItem[]),
      loadRules(live).catch(() => [] as Rule[]),
      loadVersions(live).catch(() => [] as VersionDates[]),
    ]);
    const closed = closedLags(versions);
    // The change watch's readiness windows, with the app server up; counted here from the same changes otherwise
    let wins: ServerWindow[] | null = live ? lastWindows : null;
    const winFor = (t: number): ReadinessWindow | null => {
      const w = wins?.find((x) => x.key === dayKey(t));
      return w ? fromServer(w, byId()) : null;
    };
    for (let k = 0; k < rawItems.length; k++) if (correctionVersion(rawItems[k]!)) rawItems[k] = await withFreshCorrection(live, rawItems[k]!);
    const held = live ? null : rawItems.find((i) => HELD_BACK.test(i.item_id)) ?? null;
    const sources = new Map<string, Source>(rawSources.map((s) => [s.source_id, toSource(s as unknown as Record<string, unknown>)]));
    const ours = ruleChanges(rawRules as unknown as Parameters<typeof ruleChanges>[0], domain[0], domain[1]);
    let changes: Change[] = [...rawItems.filter((i) => shown(i) && i !== held).map((i) => toChange(i, sources)), ...ours];
    const byId = () => new Map(changes.map((c) => [c.item_id, c]));
    let filters: Filters = emptyFilters();

    // Stage --------------------------------------------------------------------------------------------------------------
    shell.layout({ strip: false });
    ctx.cleanup(fitRail(shell.rail.el));
    const titleEl = h('h2', { class: 'cw-title' }, 'Six months back, twelve ahead');
    const subEl = h('div', { class: 'cw-sub' });
    const notice = h('button', { type: 'button', class: 'cw-new', hidden: true });
    const quick = seg([
      { value: 'all', label: 'All 18 months', title: 'Six months back to twelve ahead (A)' },
      { value: 'n90', label: 'Next 90 days', title: 'From today to 90 days ahead (N)' },
      { value: 'jan', label: '1 January', title: 'The weeks around 1 January 2027 (J)' },
    ], 'all', (v) => void goRange(v), { label: 'Range', small: true });
    const zoomOut = h('button', { type: 'button', title: 'Zoom out' }, '−');
    const zoomIn = h('button', { type: 'button', title: 'Zoom in' }, '+');
    const spanBtn = h('button', { type: 'button', class: 'span', title: 'The stretch on screen; press to see all 18 months' });
    const zoom = h('div', { class: 'seg zoom small', role: 'group', 'aria-label': 'Zoom' }, zoomOut, spanBtn, zoomIn);
    const affSeg = h('div', { class: 'seg small cw-aff-seg', role: 'group', 'aria-label': 'Who it affects' },
      AFFECTS.map(([k, label]) => {
        const b = h('button', { type: 'button', 'aria-pressed': 'false', 'data-aff': k, title: `Only changes that affect ${label.toLowerCase()}` }, AFFECTS_SHORT[k]);
        b.addEventListener('click', () => {
          if (filters.affects.has(k)) filters.affects.delete(k); else filters.affects.add(k);
          applyFilters();
        });
        return b;
      }));
    const modBtn = h('button', { type: 'button', class: 'btn cw-mod' }, 'Every module');
    const modPop = popover(modBtn, () => h('div', { role: 'listbox', 'aria-multiselectable': 'true' },
      h('div', { class: 'pop-h eyebrow' }, 'Modules'),
      MODULES.map(([k, label]) => {
        const n = changes.filter((c) => c.modules.includes(k)).length;
        const b = h('button', { type: 'button', class: 'row', role: 'option', 'aria-selected': String(filters.modules.has(k)) }, label, h('span', null, `${n}`));
        b.addEventListener('click', () => {
          if (filters.modules.has(k)) filters.modules.delete(k); else filters.modules.add(k);
          b.setAttribute('aria-selected', String(filters.modules.has(k)));
          applyFilters();
        });
        return b;
      }),
      h('div', { class: 'note' }, 'Pick one or more; a change shows when it touches any of them.')), { label: 'Modules', width: '20rem', align: 'end' });
    const clearBtn = button('Show every change', { kind: 'ghost', onClick: () => { filters = emptyFilters(); applyFilters(); } });
    clearBtn.hidden = true;

    const legendEl = legend([
      { label: 'In effect or final', swatch: 'solid', color: 'ink' },
      { label: 'Proposed', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
      { label: 'Expected', swatch: 'dash', color: 'ink' },
      { label: 'Needs review', swatch: 'solid', color: 'accent' },
      { label: 'Comments close', swatch: 'tick', color: 'blue' },
      { label: 'Line back to publication', swatch: 'line', color: 'faint' },
      { label: 'Same lifecycle', swatch: 'line', color: 'blue' },
      { label: 'Detected, no date yet', swatch: 'tick', color: 'faint' },
    ]);
    const head = h('header', { class: 'cw-head' },
      h('div', { class: 'cw-head-l' }, titleEl, subEl),
      h('div', { class: 'cw-head-r' },
        h('div', { class: 'cw-ctl' }, h('span', { class: 'eyebrow' }, 'Affects'), affSeg, modBtn, clearBtn),
        h('div', { class: 'cw-ctl' }, quick.el, zoom)));
    const main = h('div', { class: 'cw-main' });
    const stage = h('div', { class: 'cw-stage' }, head, h('div', { class: 'cw-legend' }, legendEl, notice), main);
    shell.body.append(stage);

    const band = new GapBand();
    const horizon = new Horizon(main, {
      domain, now,
      weight: exposureWeights,
      band: {
        height: band.height, label: band.label,
        draw: (f, y, hh) => band.draw(f, y, hh),
        hitAt: (x, y) => band.hitAt(x, y),
        tip: (hit) => band.tip(hit as GapHit),
        click: (hit) => openGap(hit as GapHit),
      },
      onSelect: (c) => openChange(c),
      onCallout: (hl, line) => {
        const t = toDay(hl.date);
        if (line == null) { openDate(t); return; }
        const items = lineItems(hl.lines[line]!, byId(), changes, t);
        if (items[0]) openChange(items[0]);
      },
      onLane: (id) => {
        if (filters.lanes.size === 1 && filters.lanes.has(id)) filters.lanes.clear(); else filters.lanes = new Set([id]);
        applyFilters();
      },
      onView: (v) => {
        spanBtn.textContent = v.span;
        spanBtn.disabled = v.f1 - v.f0 > 0.999;
        titleEl.textContent = v.f1 - v.f0 > 0.97 ? 'Six months back, twelve ahead' : `${fmtDate(v.t0)} to ${fmtDate(v.t1)}`;
      },
    });
    const axis = horizon.axis;
    zoomIn.addEventListener('click', () => void axis.zoomIn());
    zoomOut.addEventListener('click', () => void axis.zoomOut());
    spanBtn.addEventListener('click', () => void goRange('all'));
    spanBtn.textContent = axis.spanLabel();
    spanBtn.disabled = true;

    /** Hand the horizon the changes, with the deployment gap they leave. */
    function setData(): void {
      band.set(gapOf(changes, closed, today, domain[0], 30, wins));
      horizon.setData(changes);
    }

    /** The gap band: a date's group opens that day; a closed lag opens the weights story in Rules. */
    function openGap(hit: GapHit): void {
      if (hit.kind === 'closed') { void ctx.navigate('#/rules/CMS-1849-CN'); return; }
      const t = hit.group.eff;
      void axis.zoomRange(t - 12 * DAY, t + 12 * DAY, 600);
      openDate(t);
    }

    const cols = new SourcesColumn(main, { onCheck: () => void checkNow(), onCheckOne: (s) => void checkOne(s) });
    cols.setData([...sources.values()]);
    setData();
    ctx.cleanup(() => { horizon.destroy(); cols.destroy(); modPop.destroy(); });

    // The story ------------------------------------------------------------------------------------------------------------
    function story() {
      const vis = changes.filter((c) => counts(c) && passes(c, filters));
      // What takes effect: a proposal placed at the day its comments close isn't counted as taking effect that day
      const ahead = vis.filter((c) => c.at != null && c.at >= today && !!c.effective_on);
      const byDay = new Map<number, Change[]>();
      for (const c of ahead) { const l = byDay.get(c.at!) ?? []; l.push(c); byDay.set(c.at!, l); }
      const daysAhead = [...byDay.keys()].sort((a, b) => a - b);
      const soon = daysAhead.filter((t) => t <= today + 60 * DAY);
      const cluster = soon.find((t) => byDay.get(t)!.length >= 3)
        ?? soon.slice().sort((a, b) => byDay.get(b)!.length - byDay.get(a)!.length)[0] ?? daysAhead[0] ?? null;
      const items = cluster != null ? byDay.get(cluster)! : [];
      const before = cluster != null ? daysAhead.filter((t) => t < cluster).flatMap((t) => byDay.get(t)!) : [];
      const n90 = ahead.filter((c) => c.at! < today + 90 * DAY).length;
      const reviewList = vis.filter((c) => c.status === 'needs_review');
      const review = reviewList.length;
      const srcs = cols.all;
      const failing = srcs.filter((s) => statusOf(s) === 'failed').length;
      // The episodes the cluster touches: the largest count among its changes (they overlap, so they don't add up).
      const maternity = items.map(maternityCount).filter((m): m is NonNullable<typeof m> => !!m)
        .sort((a, b) => Number(b.what === 'episodes') - Number(a.what === 'episodes') || b.value - a.value)[0] ?? null;
      const matBilling = items.filter((c) => c.lifecycle_id === 'cpt-2027-maternity').length;
      // The cluster's readiness, counted by the same rule as the band's windows and the date panel
      const ready = cluster == null ? null : (!filtering(filters) ? winFor(cluster) : null) ?? dayWindow(changes, cluster, (c) => passes(c, filters));
      return { cluster, items, before, n90, review, reviewList, failing, maternity, matBilling, ready, byDay, daysAhead, srcs };
    }
    type Story = ReturnType<typeof story>;

    function headlineParts(st: Story): HeadlinePart[] {
      if (st.cluster == null) return [filtering(filters) ? 'No change in this filter takes effect in the next 12 months.' : 'No change takes effect in the next 12 months.'];
      const d = days(st.cluster) ?? 0;
      const parts: HeadlinePart[] = [
        { value: st.items.length, tone: 'accent', key: 'n' }, st.items.length === 1 ? ' change takes effect on ' : ' changes take effect on ',
        `${fmtDateLong(st.cluster)}, `, { value: d, key: 'd' }, d === 1 ? ' day from now.' : ' days from now.',
      ];
      if (st.maternity) {
        parts.push(' They touch ', { value: st.maternity.value, tone: 'accent', key: 'm' }, st.maternity.what === 'episodes' ? ' open maternity episodes.' : ' maternity encounters.');
      } else if (st.matBilling > 1) {
        parts.push(' ', { value: st.matBilling, tone: 'blue', key: 'm' }, ' of them change how maternity care is billed.');
      }
      return parts;
    }

    function lede(st: Story): string {
      const before = st.before.slice(0, 2);
      if (!before.length) return 'Each change sits at its effective date with a line back to the day it was published.';
      const list = before.map((c) => `${c.title} on ${short(c.at!)}`).join(', and ');
      return `${before.length === 1 ? 'One change comes' : `${st.before.length} changes come`} before it, ${list}.`;
    }

    let liveEl: HTMLElement | null = null;
    function rail(): RailContent {
      const st = story();
      const srcs = st.srcs;
      const email = srcs.filter((s) => statusOf(s) === 'email').length;
      const lastCheck = lastChecked(srcs);
      const tags: HTMLElement[] = [sourceTag('Federal Register, CMS, AMA, NC Medicaid, payers', lastCheck != null ? wallOf(lastCheck) : '2026-12-14')];
      if (st.maternity) tags.push(tag('sim'));
      liveEl = live ? liveTag(lastCheck == null ? null : wallOf(lastCheck)) : null;
      tags.push(liveEl ?? tag('fixture'));
      return {
        eyebrow: `Change watch · ${srcs.length} sources · ${Object.keys(LANE_LABEL).length} families`,
        headline: headlineParts(st),
        tags,
        lede: lede(st),
        kpis: [
          { key: 'n90', label: 'Next 90 days', value: st.n90, note: 'changes take effect' },
          { key: 'review', label: 'Needs review', value: st.review, tone: st.review ? 'accent' : undefined, note: 'dates to confirm' },
          { key: 'failing', label: 'Sources failing', value: st.failing, note: `${email} followed by email` },
        ],
        sections: [
          { id: 'horizon', title: 'The horizon', meta: '6 months back · 12 ahead', open: true, body: h('div', null,
            h('p', null, 'A lane for each publisher family. A change is a brick at its effective date; the hairline runs back to the day it was published. Proposals are hatched, expected events dashed, and an orange brick needs review of its dates. The more encounters and dollars a change touches, the thicker its brick.'),
            h('p', null, 'FY is the federal fiscal year, 1 October to 30 September; CY is the calendar year and PY the payment year.'),
            h('p', null, 'Wheel or pinch to zoom, drag along the dates to pick a stretch, double-click for the whole range. Zoomed in, each brick shows its four readiness steps.')) },
          { id: 'next90', title: 'Next 90 days', meta: `${st.n90} changes`, body: next90(st) },
          { id: 'review', title: 'Confirm dates', meta: `${st.review} need review`, body: reviewRows(st) },
          { id: 'ready', title: st.cluster != null ? `Ready for ${short(st.cluster)}` : 'Readiness', meta: readyMeta(st), body: readiness(st) },
          { id: 'sources', title: 'Sources', meta: `${srcs.length} · ${st.failing} failed`, body: h('div', null,
            h('p', null, `The watch reads ${srcs.length - email} sources on their own schedules, from the Federal Register's API to payer feeds and sitemaps, and parses dates and codes without a model. A model only summarizes, always with a quote, and a person confirms any date it would move.`),
            h('p', null, `${email} sources forbid polling or need a login, so they are followed by email.`)) },
        ],
        foot: 'Dates as each source publishes them. Counts of encounters, claims and episodes are Simulated.',
      };
    }

    function next90(st: Story): HTMLElement {
      const rows = st.daysAhead.filter((t) => t < today + 90 * DAY);
      const max = Math.max(1, ...rows.map((t) => st.byDay.get(t)!.length));
      return h('div', { class: 'cw-agenda' }, rows.map((t) => {
        const list = st.byDay.get(t)!;
        const b = h('button', { type: 'button', class: 'cw-ag', 'data-day': String(t), title: list.map((c) => c.title).slice(0, 8).join('\n') },
          h('span', { class: 'd' }, short(t)),
          h('span', { class: 'bar' }, h('i', { style: `width:${clamp((list.length / max) * 100, 3, 100)}%` })),
          h('span', { class: 'n' }, String(list.length)));
        b.addEventListener('click', () => { void axis.zoomRange(t - 10 * DAY, t + 12 * DAY, 600); openDate(t); });
        return b;
      }));
    }

    function reviewRows(st: Story): HTMLElement {
      if (!st.reviewList.length) return h('p', null, 'Every date on the horizon has been read by the parser or confirmed in review.');
      return h('div', { class: 'cw-agenda' }, st.reviewList.map((c) => {
        const prop = c.proposed?.effective_on ? `reads ${fmtDate(c.proposed.effective_on)}` : c.effective_on ? `takes effect ${short(c.at!)}` : 'no date yet';
        const b = h('button', { type: 'button', class: 'cw-rv', 'data-item': c.item_id, title: c.note ? plain(c.note) : c.title },
          h('i', { class: 'sq' }), h('span', { class: 't' }, c.title, h('small', null, `${c.source_name ?? c.source_id} · ${prop}`)));
        b.addEventListener('click', () => openChange(c));
        return b;
      }));
    }

    /** "32 changes · 33 of 128 steps": the cluster's window, named by the section's title; "match the filter" when one is on. */
    function readyMeta(st: Story): string {
      return st.ready ? `${stepsLine(st.ready)}${filtering(filters) ? ' · filtered' : ''}` : '';
    }

    function readiness(st: Story): HTMLElement {
      const w = st.ready;
      const n = w?.items.length ?? 0;
      return h('div', { class: 'cw-funnel' }, READINESS.map(([k, label]) => {
        const done = w?.byStep[k] ?? 0;
        return h('div', { class: 'cw-fn' }, h('span', { class: 'l' }, label),
          h('span', { class: 'bar' }, h('i', { style: `width:${(done / (n || 1)) * 100}%` })), h('span', { class: 'n' }, `${done} of ${n}`));
      }));
    }

    function subline(): void {
      const srcs = cols.all;
      const last = lastChecked(srcs);
      const n = changes.filter((c) => c.family !== 'internal').length;
      const sep = () => h('span', { class: 'dot-sep' }, ' · ');
      subEl.replaceChildren();
      append(subEl,
        `${n} changes from ${srcs.length} sources`, sep(), `${ours.length} rule versions in this window`,
        last ? [sep(), `last check ${fmtTime(wallOf(last))}`] : null,
        filtering(filters) ? [sep(), h('b', null, `${changes.filter((c) => passes(c, filters) && c.family !== 'internal').length} match the filter`)] : null);
    }

    let railBuilt = false;
    async function refreshRail(animate: boolean): Promise<void> {
      if (!railBuilt) {
        railBuilt = true;
        await shell.rail.set(rail(), { animate: animate && !autoplay });
        return;
      }
      const st = story();
      void shell.rail.headline?.set(headlineParts(st), animate);
      shell.rail.setKpis([
        { key: 'n90', label: 'Next 90 days', value: st.n90 },
        { key: 'review', label: 'Needs review', value: st.review },
        { key: 'failing', label: 'Sources failing', value: st.failing },
      ]);
      const sx = shell.rail.section('next90');
      sx?.querySelector('.sx-body > div')?.replaceChildren(next90(st));
      const m1 = sx?.querySelector('.meta');
      if (m1) m1.textContent = `${st.n90} changes`;
      const vx = shell.rail.section('review');
      vx?.querySelector('.sx-body > div')?.replaceChildren(reviewRows(st));
      const mv = vx?.querySelector('.meta');
      if (mv) mv.textContent = `${st.review} need review`;
      const rx = shell.rail.section('ready');
      rx?.querySelector('.sx-body > div')?.replaceChildren(readiness(st));
      const m2 = rx?.querySelector('.meta');
      if (m2) m2.textContent = readyMeta(st);
    }

    function applyFilters(): void {
      for (const b of affSeg.querySelectorAll<HTMLElement>('[data-aff]')) b.setAttribute('aria-pressed', String(filters.affects.has(b.dataset.aff as never)));
      modBtn.textContent = filters.modules.size ? [...filters.modules].map((m) => MODULES.find(([k]) => k === m)?.[1] ?? m).join(', ') : 'Every module';
      clearBtn.hidden = !filtering(filters);
      horizon.setFilters(filters);
      subline();
      void refreshRail(true);
    }

    // Panel ------------------------------------------------------------------------------------------------------------------
    const hooks: DetailHooks = {
      all: () => changes,
      open: (c) => openChange(c),
      openDate: (t) => openDate(t),
      toggle: (c, k, v) => toggleReadiness(c, k, v),
      review: (c, a) => review(c, a),
      rules: (id) => void ctx.navigate(`#/rules/${encodeURIComponent(id)}`),
      readiness: (t) => winFor(t) ?? dayWindow(changes, t),
      live,
    };
    let panelFor: string | null = null;
    shell.panel.onClose(() => { panelFor = null; horizon.select(null); });

    function showPanel(c: Change, extra: Extra = {}): void {
      shell.panel.open({ ...changePanel(c, hooks, extra), width: '38rem' });
    }

    // The detail route adds the snapshot's excerpt, the lifecycle and the impact as computed now; kept per item so a
    // refresh of the panel doesn't lose them.
    let extra: { id: string; x: Extra } | null = null;
    function openChange(c: Change): void {
      panelFor = c.item_id;
      horizon.select(c);
      showPanel(c, extra?.id === c.item_id ? extra.x : undefined);
      if (c.at != null && (c.at < axis.view.t0 || c.at > axis.view.t1)) void axis.zoomRange(c.at - 40 * DAY, c.at + 40 * DAY, 600);
      if (c.rule || !live) return;
      liveJson<Extra & { lifecycle?: CwItem[]; impact?: unknown }>(`changes/${encodeURIComponent(c.item_id)}`).then((d) => withFreshCorrection(live, d)).then((dd) => {
        if (panelFor !== c.item_id) return;
        const lifecycle = Array.isArray(dd.lifecycle) && dd.lifecycle.length > 1
          ? dd.lifecycle.map((x) => byId().get(x.item_id) ?? toChange(x, sources)) : undefined;
        extra = { id: c.item_id, x: { snapshot: dd.snapshot, source: dd.source, lifecycle, impact: (dd.impact ?? null) as Record<string, unknown> | null } };
        if (dd.impact) changes = changes.map((x) => (x.item_id === c.item_id ? { ...x, impact: dd.impact as Change['impact'] } : x));
        showPanel(byId().get(c.item_id) ?? c, extra.x);
      }).catch(() => { /* the list's copy is enough */ });
    }

    function openDate(t: number): void {
      panelFor = `day:${t}`;
      horizon.select(null);
      void axis.setPlayhead(t, { animate: true, emit: false });
      shell.panel.open({ ...datePanel(t, hooks), width: '38rem' });
    }

    function refreshPanel(): void {
      if (!panelFor || !shell.panel.isOpen) return;
      if (panelFor.startsWith('day:')) { shell.panel.open({ ...datePanel(Number(panelFor.slice(4)), hooks), width: '38rem' }); return; }
      const c = byId().get(panelFor);
      if (c) showPanel(c, extra?.id === c.item_id ? extra.x : undefined);
    }

    // Writes -------------------------------------------------------------------------------------------------------------------
    function upsert(raw: CwItem, fresh: boolean): Change {
      const c = toChange(raw, sources);
      const i = changes.findIndex((x) => x.item_id === c.item_id);
      if (!shown(raw) || (i < 0 && !within(raw, domain[0], domain[1]))) { changes = changes.filter((x) => x.item_id !== c.item_id); return c; }
      if (i >= 0) { c.fresh = changes[i]!.fresh || fresh; changes = changes.map((x, j) => (j === i ? c : x)); } else { c.fresh = fresh; changes = [...changes, c]; }
      return c;
    }

    async function toggleReadiness(c: Change, key: string, value: boolean): Promise<void> {
      const next = { ...readinessOf(c), [key]: value };
      if (live) {
        const out = await send('PATCH', `changes/${encodeURIComponent(c.item_id)}/readiness`, { [key]: value, by: 'Coding command center' });
        upsert(out.item_id ? (out as unknown as CwItem) : { ...c, readiness: next }, false);
        wins = serverWindows(out) ?? wins;
      } else {
        upsert({ ...c, readiness: next }, false);
      }
      setData();
      refreshPanel();
      void refreshRail(true);
    }

    async function review(c: Change, action: 'confirm' | 'dismiss' | 'edit', dates?: Record<string, string>): Promise<string[]> {
      let warnings: string[] = [];
      if (live) {
        const out = await send('POST', `changes/${encodeURIComponent(c.item_id)}/review`, { action, by: 'Coding command center', ...(dates ?? {}) });
        if (out.error) throw new Error(String(out.message ?? out.error));
        if (out.item_id) upsert(out as unknown as CwItem, false);
        warnings = Array.isArray(out.warnings) ? (out.warnings as string[]) : [];
      } else {
        const applied = action === 'confirm' ? { ...(c.proposed ?? {}) } : action === 'edit' ? { ...(dates ?? {}) } : {};
        upsert({ ...c, ...applied, proposed: null, status: action === 'dismiss' ? 'dismissed' : 'confirmed', reviewed_by: 'you' } as unknown as CwItem, false);
      }
      setData();
      if (action === 'dismiss') shell.panel.close(); else refreshPanel();
      void refreshRail(true);
      return warnings;
    }

    // Live events ----------------------------------------------------------------------------------------------------------------
    let check: { pending: Set<string>; total: number; fresh: string[]; failed: number; timer: number; one?: string } | null = null;
    const current = () => check;
    let lastNew: string | null = null;
    let lastAuto: string | null = null;

    ctx.on('source', (data) => {
      const raw = data as unknown as Record<string, unknown>;
      const id = String(raw.source_id ?? '');
      if (!id) return;
      const s = toSource(raw, sources.get(id));
      sources.set(id, s);
      cols.update(s);
      subline();
      const last = lastChecked(cols.all);
      if (liveEl && last != null) liveEl.textContent = `Live · ${fmtTime(wallOf(last))}`;
      // A check the watch ran on its own schedule, not from this screen: a quiet five-second stamp where the checks
      // report, and a ring on the Live badge and on the source's row.
      if (!check?.pending.has(id)) {
        lastAuto = id;
        const st = statusOf(s);
        const name = s.name.replace(/\s*\([^)]*\)\s*$/, '').replace(/^(Federal Register)\b.*$/, '$1');
        cols.stamp(`${name} checked ${fmtTime(wallOf(instant(s.last_checked_ts) ?? Date.now()))} · ${st === 'no_change' ? 'no change' : st === 'failed' ? 'failed' : 'new items read'}`);
        if (liveEl) void ringOnce(liveEl, { color: 'blue', spread: 8 });
      }
      if (check?.pending.has(id)) {
        check.pending.delete(id);
        if (statusOf(s) === 'failed') check.failed++;
        const done = check.total - check.pending.size;
        cols.setProgress(check.one ? `Checking ${check.one}` : `Checking ${check.total} ${check.total === 1 ? 'source' : 'sources'} · ${done} done`, done, check.total);
        if (!check.pending.size) finishCheck();
      }
    });

    ctx.on('change', (data) => {
      const ev = changeEvent(data);
      if (!ev) return;
      // The windows come with a readiness event; after any other, they're asked for again
      const w2 = serverWindows(data);
      if (w2) wins = w2; else if (live) refetchWindows();
      if (correctionVersion(ev.item)) { void withFreshCorrection(live, ev.item).then((item) => onChange({ ...ev, item })); return; }
      onChange(ev);
    });

    function onChange(ev: { action: string; item: CwItem }): void {
      const known = changes.some((c) => c.item_id === ev.item.item_id);
      const isNew = !known && ev.action === 'new';
      const c = upsert(ev.item, isNew);
      const kept = changes.some((x) => x.item_id === c.item_id);
      if (!known && !kept) return;
      setData();
      subline();
      if (isNew && kept) arrived(c);
      if (panelFor === c.item_id) refreshPanel();
      void refreshRail(true);
    }

    // Auto refresh. The stream brings each check and each change as the backend publishes it. When the server says
    // events may have been lost, or the stream opens again after a drop, the view reloads; while the stream is down it
    // polls every minute; and every five minutes it reloads anyway, in case a proxy held an event back.
    ctx.cleanup(ctx.stream.onGap(() => void reload()));
    let streamWas = ctx.stream.status;
    ctx.cleanup(ctx.stream.onStatus((st) => {
      if (st === 'open' && streamWas !== 'open' && streamWas !== 'connecting') void reload();
      streamWas = st;
    }));
    let lastLoad = Date.now();
    let loading = false;
    const poller = window.setInterval(() => {
      if (!live || check || loading) return;
      if (ctx.stream.status !== 'open' || Date.now() - lastLoad > 5 * 60_000) void reload();
    }, 60_000);
    ctx.cleanup(() => clearInterval(poller));

    let winTimer = 0;
    function refetchWindows(): void {
      clearTimeout(winTimer);
      winTimer = window.setTimeout(() => {
        void liveJson<unknown>('changes/readiness').then((r) => {
          const w2 = serverWindows(r);
          if (!w2 || ctx.signal.aborted) return;
          wins = w2;
          setData();
          if (panelFor?.startsWith('day:')) refreshPanel();
          void refreshRail(false);
        }).catch(() => undefined);
      }, 250);
    }
    ctx.cleanup(() => clearTimeout(winTimer));

    /** Fetch the sources and the changes again and fold them in: moved sources update their rows, new changes ring. */
    async function reload(): Promise<void> {
      if (!live || loading) return;
      loading = true;
      try {
        const [s2, c0] = await Promise.all([loadSources(true).catch(() => null), loadChanges(true).catch(() => null)]);
        const c2 = c0 ? await Promise.all(c0.map((i) => withFreshCorrection(true, i))) : null;
        if (ctx.signal.aborted) return;
        lastLoad = Date.now();
        if (c0) wins = lastWindows ?? wins;
        if (s2) {
          for (const raw of s2) {
            const prev = sources.get(raw.source_id);
            const s = toSource(raw as unknown as Record<string, unknown>);
            sources.set(raw.source_id, s);
            if (!prev || prev.last_checked_ts !== s.last_checked_ts || prev.last_status !== s.last_status) cols.update(s);
          }
          const last = lastChecked(cols.all);
          if (liveEl && last != null) liveEl.textContent = `Live · ${fmtTime(wallOf(last))}`;
        }
        if (c2) {
          const known = new Set(changes.map((c) => c.item_id));
          const fresh = c2.filter((i) => shown(i) && !known.has(i.item_id) && within(i, domain[0], domain[1]));
          changes = [...c2.filter((i) => shown(i)).map((i) => {
            const c = toChange(i, sources);
            const was = changes.find((x) => x.item_id === i.item_id);
            if (was?.fresh) c.fresh = true;
            return c;
          }), ...ours];
          setData();
          // A burst after a long gap rings the newest few only.
          fresh.sort((a, b) => (b.detected_ts ?? '').localeCompare(a.detected_ts ?? '')).slice(0, 3)
            .forEach((i) => { const c = byId().get(i.item_id); if (c) arrived(c); });
          if (panelFor && !panelFor.startsWith('day:')) refreshPanel();
        }
        subline();
        void refreshRail(true);
      } finally {
        loading = false;
      }
    }

    function arrived(c: Change): void {
      lastNew = c.item_id;
      if (check) check.fresh.push(c.item_id);
      notice.hidden = false;
      notice.replaceChildren(h('span', { class: 'k' }, 'New'), h('span', { class: 't' }, c.title), h('span', { class: 'm' }, `${(c.source_name ?? c.source_id).replace(/\s*\([^)]*\)\s*$/, '')} · ${fmtTime(wallNow())}`));
      notice.title = `${c.title} · ${c.source_name ?? c.source_id}`;
      notice.onclick = () => openChange(byId().get(c.item_id) ?? c);
      requestAnimationFrame(() => void ringOnce(notice, { color: 'accent', spread: 10 }));
      horizon.ring(c.item_id, 'accent');
      setTimeout(() => {
        changes = changes.map((x) => (x.item_id === c.item_id ? { ...x, fresh: false } : x));
        setData();
      }, 9000);
    }

    // Checks ---------------------------------------------------------------------------------------------------------------------
    function startCheck(ids: string[], one?: string): void {
      if (check) clearTimeout(check.timer);
      check = { pending: new Set(ids), total: ids.length, fresh: [], failed: 0, timer: window.setTimeout(() => finishCheck(true), 150_000), one };
      cols.checkBtn.disabled = true;
      cols.setResult('');
      cols.setProgress(one ? `Checking ${one}` : `Checking ${ids.length} ${ids.length === 1 ? 'source' : 'sources'} · 0 done`, 0, ids.length);
    }

    function finishCheck(timedOut = false): void {
      if (!check) return;
      const c = check;
      check = null;
      clearTimeout(c.timer);
      cols.checkBtn.disabled = false;
      cols.setProgress('');
      const n = c.total - c.pending.size;
      const parts = [`Checked ${n} ${n === 1 ? 'source' : 'sources'} at ${fmtTime(wallNow())}`,
        c.fresh.length ? `${c.fresh.length} new ${c.fresh.length === 1 ? 'change' : 'changes'}` : 'no new changes',
        c.failed ? `${c.failed} failed` : '', !live ? 'simulated with fixture data' : ''];
      if (timedOut && c.pending.size) parts.push(`${c.pending.size} still running`);
      cols.setResult(parts.filter(Boolean).join(' · '), c.fresh.length ? 'accent' : c.failed ? 'fail' : 'ok');
    }

    async function checkNow(): Promise<void> {
      if (check) return;
      if (!live) { await simulateCheck(); return; }
      cols.checkBtn.disabled = true;
      try {
        const r = (await api.changesCheck()) as { due?: string[] };
        const due = Array.isArray(r.due) ? r.due : [];
        if (!due.length) {
          cols.checkBtn.disabled = false;
          const next = cols.all.filter((s) => statusOf(s) !== 'email' && s.next_check_ts).sort((a, b) => a.next_check_ts!.localeCompare(b.next_check_ts!))[0];
          cols.setResult(next ? `No source is due yet. ${next.name} is next, ${until(next.next_check_ts)}.` : 'No source is due yet.', 'ok');
          return;
        }
        startCheck(due);
      } catch (err) {
        cols.checkBtn.disabled = false;
        cols.setResult(`The check didn't start (${(err as Error).message}).`, 'fail');
      }
    }

    async function checkOne(s: Source): Promise<void> {
      if (check) return;
      if (!live) { await simulateCheck([s]); return; }
      startCheck([s.source_id], s.name);
      try {
        const out = await send('POST', 'changes/check', { source_id: s.source_id });
        if (out.status === 'busy') { cols.setResult(`${s.name} is being checked already.`); current()?.pending.clear(); finishCheck(); return; }
        // The 'source' event normally ends the check; this covers a stream that is down.
        setTimeout(() => {
          const c = current();
          if (c?.one !== s.name) return;
          const src = toSource({ ...out, last_checked_ts: nyStamp() }, sources.get(s.source_id));
          sources.set(s.source_id, src);
          cols.update(src);
          c.pending.clear();
          finishCheck();
        }, 2000);
      } catch (err) {
        current()?.pending.clear();
        finishCheck();
        cols.setResult(`${s.name} couldn't be checked (${(err as Error).message}).`, 'fail');
      }
    }

    /** Snapshot data: the checks run on this screen, one source at a time, and the source of the held-back bulletin
     *  brings it, as the real check of the Blue Cross NC index did. */
    async function simulateCheck(only?: Source[]): Promise<void> {
      const heldSrc = held?.source_id ?? '';
      const list = (only ?? cols.all.filter((s) => statusOf(s) !== 'email')).slice()
        .sort((a, b) => Number(a.source_id === heldSrc) - Number(b.source_id === heldSrc) || (a.next_check_ts ?? '').localeCompare(b.next_check_ts ?? ''));
      startCheck(list.map((s) => s.source_id), only?.[0]?.name);
      for (const s of list) {
        await new Promise((r) => setTimeout(r, only ? 700 : Math.max(60, Math.min(380, 6000 / list.length))));
        if (ctx.signal.aborted) return;
        const at = new Date();
        const brings = !!held && s.source_id === heldSrc && !changes.some((c) => c.item_id === held.item_id);
        const status = brings || s.last_status === 'failed' || s.last_status === 'ok' ? 'ok' : 'no_change';
        if (brings) ctx.stream.emitLocal('change', { action: 'new', item: { ...held, detected_ts: nyStamp(at.getTime()), source_name: s.name } } as never);
        ctx.stream.emitLocal('source', {
          ...s, status, last_status: status, last_error: null, last_checked_ts: nyStamp(at.getTime()),
          next_check_ts: nyStamp(at.getTime() + s.cadence_minutes * 60000),
        } as never);
      }
    }

    /** Snapshot data: what the scheduler does every few minutes, done once here, for the demo. The source whose check is
     *  oldest is read again and answers as it did last time. */
    function simulateScheduled(): void {
      const s = cols.all.filter((x) => statusOf(x) !== 'email' && x.source_id !== held?.source_id)
        .sort((a, b) => (a.last_checked_ts ?? '').localeCompare(b.last_checked_ts ?? ''))[0];
      if (!s) return;
      const at = Date.now();
      ctx.stream.emitLocal('source', {
        ...s, status: s.last_status ?? 'no_change', last_status: s.last_status, last_error: null, last_checked_ts: nyStamp(at),
        next_check_ts: nyStamp(at + s.cadence_minutes * 60000),
      } as never);
    }

    // Ranges and keys ------------------------------------------------------------------------------------------------------------
    async function goRange(v: string): Promise<void> {
      quick.set(v as 'all');
      if (v === 'all') await axis.reset(700);
      else if (v === 'n90') await axis.zoomRange(today - 5 * DAY, today + 92 * DAY, 800);
      else if (v === 'jan') await axis.zoomRange(toDay('2026-12-22'), toDay('2027-01-13'), 800);
    }

    ctx.keys([
      { key: 'c', label: 'Check every source that is due', run: () => void checkNow() },
      { key: 'n', label: 'Show the next 90 days', run: () => void goRange('n90') },
      { key: 'j', label: 'Show the weeks around 1 January', run: () => void goRange('jan') },
      { key: 'a', label: 'Show all 18 months', run: () => void goRange('all') },
    ]);

    subline();
    await refreshRail(true);
    if (ctx.route.params.id) { const c = byId().get(ctx.route.params.id); if (c) openChange(c); }

    // The demo ---------------------------------------------------------------------------------------------------------------------
    const cptId = byId().has('ama-cpt-2027') ? 'ama-cpt-2027' : 'cw-cpt-2027';
    const waiting = story().reviewList;
    const reviewId = (waiting.find((c) => c.propAt != null && c.pub != null && c.propAt < c.pub) ?? waiting[0])?.item_id;
    const ringBand = (kind: 'closed' | 'overdue' | 'due') => {
      const r = band.spot(kind);
      if (!r) return Promise.resolve();
      const at = axis.el.getBoundingClientRect();
      return ringOnce({ x: at.left + r.x + Math.min(r.w, 40) / 2, y: at.top + r.y + r.h / 2 }, { color: 'accent', spread: 18, ms: 1100 });
    };
    const waitFor = async (fn: () => boolean, ms: number) => {
      const t0 = Date.now();
      while (!fn() && Date.now() - t0 < ms && !ctx.signal.aborted) await new Promise((r) => setTimeout(r, 120));
    };
    const steps: Step[] = [
      step.wait(400, 'headline'),
      step.act(() => shell.rail.play()),
      step.wait(2600),
      // The watch at work: a check the scheduler runs lands on its own, and the times move.
      step.act(() => shell.rail.open('sources')),
      step.act(() => { if (!live) window.setTimeout(simulateScheduled, 1200); }),
      step.act(() => waitFor(() => !!lastAuto, live ? 45000 : 5000), 'a check on its own'),
      step.wait(900),
      step.highlight(() => (lastAuto ? document.querySelector(`.cw-src[data-src="${lastAuto}"]`) : null), { ring: 'blue', hold: 1200 }),
      step.highlight('.cw-src-res', { ring: 'text', hold: 1200 }),
      step.highlight('.cw-sub', { ring: 'text', hold: 1000 }),
      step.highlight('.rail .tag.live', { ring: 'blue', hold: 800 }),
      // What is in effect, or due within 30 days, and not ready here
      step.act(() => ringBand('overdue'), 'not ready here'),
      step.wait(300),
      step.act(() => ringBand('due')),
      step.wait(300),
      step.act(() => ringBand('closed')),
      step.act(() => goRange('n90'), 'next 90 days'),
      step.act(() => shell.rail.open('next90')),
      step.wait(1500),
      step.highlight('.cw-co[data-date="2027-03-01"] .cw-co-h', { ring: 'blue', hold: 1000 }),
      step.highlight('.cw-co[data-date="2027-04-01"] .cw-co-h', { ring: 'blue', hold: 800 }),
      step.act(() => goRange('jan'), 'the 1 January cluster'),
      step.wait(1000),
      step.highlight('.cw-co[data-date="2027-01-01"] .cw-co-h', { click: true, hold: 2200 }),
      step.act(() => shell.rail.open('ready')),
      step.wait(1200),
      step.highlight(`.side .cw-day-r[data-item="${cptId}"]`, { click: true, hold: 1400, mark: 'a detail panel' }),
      step.wait(700),
      step.highlight('.side .cw-sec:first-child', { ring: 'text', hold: 1100 }),
      step.highlight('.side .cw-aff', { ring: 'text', hold: 900 }),
      step.highlight('.side .cw-proj', { ring: 'text', hold: 1200 }),
      step.highlight('.side .cw-ready', { ring: 'blue', hold: 1200 }),
      step.highlight('.side .cw-life', { ring: 'blue', hold: 1300 }),
      ...(reviewId ? [
        step.act(() => shell.rail.open('review'), 'confirm dates'),
        step.wait(900),
        step.highlight(`.rail .cw-rv[data-item="${reviewId}"]`, { click: true, hold: 1100 }),
        step.highlight('.side .cw-review', { ring: 'accent', hold: 2200 }),
      ] : []),
      step.act(() => shell.panel.close()),
      step.act(() => goRange('all'), 'a live check'),
      step.act(() => shell.rail.open('sources')),
      step.wait(800),
      step.highlight('.cw-check', { click: true, hold: 500 }),
      step.act(() => waitFor(() => !!lastNew || !check, 16000)),
      step.wait(2000),
      step.act(async () => { if (lastNew && !notice.hidden) await ringOnce(notice, { color: 'accent' }); }),
      step.highlight('.cw-new:not([hidden])', { click: true, ring: false, hold: 2200, mark: 'the new item' }),
      step.wait(1500, 'end'),
    ];
    ctx.demo(steps);

    return {
      update(route) {
        const id = route.params.id;
        const c = id ? byId().get(id) : undefined;
        if (c) openChange(c);
      },
      unmount() { stage.remove(); },
    };
  },
});
