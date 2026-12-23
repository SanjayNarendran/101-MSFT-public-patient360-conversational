// The plain Changes page's data: GET /api/changes/plain, the change watch's items in plain words (what changes, who
// publishes it, when it takes effect, what it touches here, which demo patients, what we do and how ready we are).
// Without an app server the page reads snapshot.json, the same route's answer. While the plain route isn't there, the
// page reads the change watch's own list (GET /api/changes) and says less about each change.

import { api, type CwItem, type CwSource } from '../../api';
import { viewSnapshot } from '../snapshots';

export type Status = 'past' | 'in_force' | 'upcoming' | 'proposed' | 'expected';
export const AREAS = ['Hospital inpatient', 'Outpatient and ED', 'Physician billing', 'Quality', 'Payers', 'State'] as const;
export type Area = (typeof AREAS)[number];

export const STATUS_LABEL: Record<Status, string> = {
  past: 'Past', in_force: 'In force', upcoming: 'Upcoming', proposed: 'Proposed', expected: 'Expected',
};
/** What each status means, for the page's key. */
export const STATUS_MEANS: Record<Status, string> = {
  past: 'Took effect and has since been replaced by a later version.',
  in_force: 'Applies today.',
  upcoming: 'Final and published; takes effect on the date shown.',
  proposed: 'Published for comment; the final version may differ.',
  expected: 'Known to be coming on a regular schedule; not published yet.',
};

export interface Figure { label: string; value: number; unit: 'count' | 'dollars' }
export interface DemoPatient { pat_id: string; name: string; csn?: string | null; encounter?: string | null; line?: string | null; link?: string | null }
export interface Step { step: string; label: string; done: boolean; by?: string | null; basis?: string | null }

export interface PlainItem {
  id: string;
  plain_title: string;
  what_changes: string;
  who_publishes: string;
  publisher_name?: string | null;
  source_url?: string | null;
  effective_on: string | null;
  published_on?: string | null;
  deployed_on?: string | null;
  ends_on?: string | null;
  status: Status;
  status_label?: string;
  areas: Area[];
  affects?: string[];
  here?: {
    text?: string | null; figures?: Figure[]; billed?: number | null; projected?: number | null; label?: string | null;
    /** How the figures were counted: changes counted the same way share a calculation, and a payer's bulletin names its
     *  payers (its figures are that payer's part of the total). */
    impact?: { calc?: string | null; payers?: { label?: string | null } | null } | null;
  } | null;
  demo_patients?: DemoPatient[];
  what_we_do?: string | null;
  readiness?: { steps: Step[]; done: number; total: number } | null;
  terms?: string[];
  importance?: 'major' | 'minor';
  kind?: string | null;
  /** The change watch's items and the registry's versions behind the change. */
  watch_ids?: string[];
  version_ids?: string[];
}

export interface PlainPayload {
  today: string;
  from: string;
  to: string;
  last_checked?: { at?: string | null; sources_checked?: number; sources_failed?: number; next_check_at?: string | null } | null;
  summary?: { total?: number; next_90_days?: { from: string; to: string; count: number; item_ids?: string[] } } | null;
  glossary?: Record<string, string>;
  items: PlainItem[];
  /** Where the figures came from: the plain route, its snapshot, or the change watch's own list (less said). */
  basis: 'plain' | 'snapshot' | 'watch';
}

export const FROM = '2025-01-01';
export const TO = '2028-12-31';

/** Local midnight of a calendar date. */
export function day(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number) as [number, number, number];
  return new Date(y, m - 1, d).getTime();
}
export const DAY = 864e5;
export const monthKey = (iso: string) => iso.slice(0, 7);

/** "in 17 days", "today", "3 days ago", "in 9 months", "2 years ago". */
export function relative(iso: string, today: string): string {
  const d = Math.round((day(iso) - day(today)) / DAY);
  if (d === 0) return 'today';
  if (d === 1) return 'tomorrow';
  if (d === -1) return 'yesterday';
  const a = Math.abs(d);
  const words = a < 60 ? `${a} days` : a < 730 ? `${Math.round(a / 30.44)} months` : `${Math.round(a / 365.25)} years`;
  return d > 0 ? `in ${words}` : `${words} ago`;
}

async function liveJson<T>(path: string): Promise<T> {
  const r = await fetch(new URL(path, api.state.base).href, { headers: { accept: 'application/json' } });
  if (!r.ok || r.headers.get('x-ccc-offline')) throw new Error(`${path.split('?')[0]} answered ${r.status}`);
  return (await r.json()) as T;
}

/** The plain list: live from the app server, else its snapshot. */
export async function loadPlain(): Promise<PlainPayload> {
  const live = api.state.mode === 'live';
  if (live) {
    if (await hasPlain()) {
      try {
        const p = await liveJson<Omit<PlainPayload, 'basis'>>(`changes/plain?from=${FROM}&to=${TO}`);
        if (Array.isArray(p.items)) return { ...p, basis: 'plain' };
      } catch { /* the change watch's own list, below */ }
    }
    const [c, s] = await Promise.all([
      liveJson<{ items?: CwItem[] }>('changes'),
      liveJson<{ sources?: CwSource[] }>('changes/sources').catch(() => ({ sources: [] as CwSource[] })),
    ]);
    return fromWatch(c.items ?? [], s.sources ?? []);
  }
  try {
    const snap = await viewSnapshot('changesplain/snapshot') as Omit<PlainPayload, 'basis'>;
    if (Array.isArray(snap.items)) return { ...snap, basis: 'snapshot' };
  } catch { /* no plain snapshot yet */ }
  const old = await viewSnapshot('changes/snapshot') as { changes: { items: CwItem[] }; sources: { sources: CwSource[] } };
  return fromWatch(old.changes.items, old.sources.sources);
}

/** Whether the app server serves the plain list yet (its health lists its routes), so the page never asks a route that
 *  isn't there. */
let plainP: Promise<boolean> | null = null;
function hasPlain(): Promise<boolean> {
  return (plainP ??= liveJson<{ paths?: { path: string }[] }>('health')
    .then((hh) => !!hh.paths?.some((x) => x.path === '/api/changes/plain'))
    .catch(() => false)
    .then((ok) => { if (!ok) setTimeout(() => { plainP = null; }, 60_000); return ok; }));
}

/** "Last checked" again, without the items: the plain route's own answer, or the sources list. */
export async function loadChecked(): Promise<PlainPayload['last_checked']> {
  if (api.state.mode !== 'live') return null;
  if (await hasPlain()) {
    try {
      const p = await liveJson<{ last_checked?: PlainPayload['last_checked'] }>(`changes/plain?from=${FROM}&to=${FROM}`);
      if (p.last_checked) return p.last_checked;
    } catch { /* the sources, below */ }
  }
  const s = await liveJson<{ sources?: CwSource[] }>('changes/sources');
  return checkedOf(s.sources ?? []);
}

export function checkedOf(sources: CwSource[]): NonNullable<PlainPayload['last_checked']> {
  const polled = sources.filter((x) => x.last_checked_ts);
  const at = polled.map((x) => x.last_checked_ts!).sort().pop() ?? null;
  return { at, sources_checked: polled.length, sources_failed: sources.filter((x) => x.last_status === 'failed').length };
}

// The change watch's own list, said plainly -------------------------------------------------------------------------------

const PUBLISHER: [RegExp, string][] = [
  [/^(fr|ecfr)-/, 'Federal Register'], [/^cms|^mln/, 'CMS'], [/^ama/, 'AMA'], [/^(cdc|nchs)/, 'CDC (NCHS)'],
  [/^(ncm|nctracks|nc-)/, 'NC Medicaid'], [/^nc/, 'North Carolina'], [/^bcbsnc/, 'Blue Cross NC'], [/^uhc/, 'UnitedHealthcare'],
  [/^cigna/, 'Cigna'], [/^aetna/, 'Aetna'], [/^amerihealth/, 'AmeriHealth Caritas NC'], [/^(cch|carolina)/, 'Carolina Complete Health'],
  [/^ecqi|^vsac/, 'CMS (eCQI)'], [/^tjc/, 'The Joint Commission'], [/^ahrq/, 'AHRQ'], [/^acog/, 'ACOG'], [/^coding/, 'AHA Coding Clinic'],
];
const AREA_BY_LETTER: Record<string, Area> = { F: 'Hospital inpatient', P: 'Physician billing', Q: 'Quality', V: 'State', Y: 'Payers' };
const AREA_BY_MODULE: Record<string, Area> = {
  inpatient: 'Hospital inpatient', births: 'Hospital inpatient', status: 'Hospital inpatient', outpatient: 'Outpatient and ED',
  emergency: 'Outpatient and ED', profee: 'Physician billing', quality: 'Quality', denials: 'Payers', hcc: 'Payers',
};

function fromWatch(items: CwItem[], sources: CwSource[]): PlainPayload {
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const fam = new Map(sources.map((s) => [s.source_id, s.family]));
  const out: PlainItem[] = [];
  for (const it of items) {
    const x = it as CwItem & { confirmed_by?: string | null; source_name?: string | null; deployed_on?: string | null };
    if (x.confirmed_by || x.status === 'dismissed') continue;
    const eff = x.effective_on ?? null;
    if (eff && (eff < FROM || eff > TO)) continue;
    const areas = new Set<Area>();
    for (const a of x.affects ?? []) if (AREA_BY_LETTER[a]) areas.add(AREA_BY_LETTER[a]!);
    for (const m of x.modules ?? []) if (AREA_BY_MODULE[m]) areas.add(AREA_BY_MODULE[m]!);
    const f = fam.get(x.source_id);
    if (f === 'state') areas.add('State');
    if (f === 'payers') areas.add('Payers');
    if (f === 'quality') areas.add('Quality');
    const status: Status = x.kind === 'expected' ? 'expected' : (x.kind === 'proposed' || x.kind === 'meeting') && (!eff || eff > today) ? 'proposed'
      : eff && eff > today ? 'upcoming' : eff && day(eff) < day(today) - 365 * DAY ? 'past' : 'in_force';
    const im = (x.impact ?? null) as { basis?: string; dollars?: number; forecast?: { dollars?: number } } | null;
    const r = (x.readiness ?? {}) as Record<string, boolean>;
    const steps: Step[] = [['rule_drafted', 'Rule drafted'], ['tests_passing', 'Tests passing'], ['approved', 'Approved'], ['staff_told', 'Staff told']]
      .map(([k, l]) => ({ step: k!, label: l!, done: r[k!] === true }));
    out.push({
      id: x.item_id, plain_title: x.title, what_changes: firstSentences(x.summary ?? '', 2),
      who_publishes: PUBLISHER.find(([re]) => re.test(x.source_id))?.[1] ?? (x.source_name ?? x.source_id),
      publisher_name: x.source_name ?? null, source_url: x.url ?? null, effective_on: eff, published_on: x.published_on ?? null,
      deployed_on: x.deployed_on ?? null, status, areas: AREAS.filter((a) => areas.has(a)),
      here: im?.basis ? { text: im.basis, billed: im.dollars ?? null, projected: im.forecast?.dollars ?? null, label: 'Simulated' } : null,
      readiness: { steps, done: steps.filter((s) => s.done).length, total: 4 },
      importance: x.source_id.startsWith('bcbsnc') || x.source_id.startsWith('uhc') || x.source_id.startsWith('cigna') ? 'minor' : 'major',
    });
  }
  out.sort((a, b) => (a.effective_on ?? '9999').localeCompare(b.effective_on ?? '9999') || a.plain_title.localeCompare(b.plain_title));
  return { today, from: FROM, to: TO, last_checked: checkedOf(sources), items: out, basis: 'watch' };
}

function firstSentences(text: string, n: number): string {
  const parts = text.replace(/\s+/g, ' ').trim().match(/[^.!?]+[.!?]+(\s|$)/g);
  return parts ? parts.slice(0, n).join('').trim() : text.trim();
}

// Grouping and filters ------------------------------------------------------------------------------------------------------

export interface Filters { area: Area | 'all'; status: Status | 'all' | 'not_final'; all: boolean }
export const emptyFilters = (): Filters => ({ area: 'all', status: 'all', all: false });

export function passes(it: PlainItem, f: Filters): boolean {
  if (!f.all && it.importance === 'minor') return false;
  if (f.area !== 'all' && !it.areas.includes(f.area)) return false;
  if (f.status === 'not_final') return it.status === 'proposed' || it.status === 'expected';
  if (f.status !== 'all' && it.status !== f.status) return false;
  return true;
}

export const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const monthName = (key: string) => `${MONTHS[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;
