// The change watch's data: items and sources as the app server sends them (SPEC 3.6, server/api_changes.py) or as the
// fixtures carry them, normalized to one shape. Live items carry family, source_name and impact {status, counts};
// fixture items carry neither, so the family comes from the source and the impact from {encounters, dollars}.

import { toMs, wallNow, zoneParts } from '../../kit';
import type { Affects, ChangeKind, CwItem, CwSource, SourceFamily } from '../../api';

export const DAY = 864e5;

export const LANES: { id: SourceFamily; label: string }[] = [
  { id: 'federal', label: 'Federal rules' },
  { id: 'code_sets', label: 'Code sets' },
  { id: 'quality', label: 'Quality programs' },
  { id: 'state', label: 'State' },
  { id: 'payers', label: 'Payers' },
  { id: 'clinical', label: 'Clinical guidance' },
  { id: 'internal', label: 'Our own rules' },
];
export const LANE_LABEL = Object.fromEntries(LANES.map((l) => [l.id, l.label])) as Record<SourceFamily, string>;

export const AFFECTS: [Affects, string][] = [
  ['F', 'Facility coding'], ['P', 'Professional billing'], ['Q', 'Quality reporting'],
  ['V', 'Vital records'], ['Y', 'Payers'], ['C', 'Documentation'],
];
export const AFFECTS_LABEL = Object.fromEntries(AFFECTS) as Record<Affects, string>;
/** The filter's buttons: a word each. */
export const AFFECTS_SHORT: Record<Affects, string> = { F: 'Facility', P: 'Professional', Q: 'Quality', V: 'Vital', Y: 'Payers', C: 'Documentation' };

export const MODULES: [string, string][] = [
  ['inpatient', 'Inpatient'], ['births', 'Births'], ['quality', 'Quality'], ['profee', 'Professional fees'],
  ['outpatient', 'Outpatient'], ['denials', 'Denials'], ['hcc', 'Risk adjustment'], ['emergency', 'Emergency'],
  ['status', 'Patient status'], ['crossrecord', 'Cross-record'],
];
export const MODULE_LABEL = Object.fromEntries(MODULES) as Record<string, string>;

export const KIND_LABEL: Record<ChangeKind, string> = {
  final: 'Final', proposed: 'Proposed', correction: 'Correction', bulletin: 'Bulletin', guidance: 'Guidance',
  meeting: 'Meeting', expected: 'Expected',
};
export const STATUS_LABEL: Record<string, string> = {
  detected: 'Detected', needs_review: 'Needs review', confirmed: 'Confirmed', dismissed: 'Dismissed',
};
export const METHOD_LABEL: Record<string, string> = {
  api: 'API', sitemap: 'sitemap', file: 'file', rss: 'RSS', json_index: 'JSON index', page: 'page', email: 'email',
};

export const READINESS: [string, string][] = [
  ['rule_drafted', 'Rule drafted'], ['tests_passing', 'Tests passing'], ['approved', 'Approved'], ['staff_told', 'Staff told'],
];

/** A change as the view uses it. */
export interface Change extends CwItem {
  family: SourceFamily;
  source_name?: string;
  /** Effective date (or the comment deadline when there is none): where the change sits. */
  at: number | null;
  pub: number | null;
  close: number | null;
  /** 0 settled, 1 proposed or a meeting, 2 expected. */
  certainty: 0 | 1 | 2;
  /** From the rules registry rather than a publisher. */
  rule?: { rule_id: string; version: string; version_id: string; status: string };
  /** Arrived while the view was open. */
  fresh?: boolean;
  /** Dates a reader proposed, held for a person (CW's `proposed`), and its explanation (`note`). */
  proposed?: { published_on?: string | null; effective_on?: string | null; comment_close_on?: string | null } | null;
  note?: string | null;
  /** An expected item that this detected one matched, and the other way round. */
  confirmed_by?: string | null;
  confirms?: string[] | null;
  /** The proposed effective date, when there is one. */
  propAt?: number | null;
}

export interface Source extends CwSource {
  items?: number;
  note?: string | null;
}

const FAMILY_BY_PREFIX: [RegExp, SourceFamily][] = [
  [/^(fr-|ecfr|cms-enforcement|cms-newsroom|cms-pfs|cms-sitemap-rules|cms-hcc|cms-mln)/, 'federal'],
  [/^(cms-|ama-|nchs-|coding-clinic)/, 'code_sets'],
  [/^(ecqi|tjc|ahrq|cdc|vsac|cms-pdc)/, 'quality'],
  [/^(ncm-|nc-|nctracks|hl7-)/, 'state'],
  [/^(acog|ajog|jognn|pubmed|smfm|awhonn)/, 'clinical'],
];

export function familyOf(it: Partial<CwItem> & { family?: string }, sources: Map<string, Source>): SourceFamily {
  if (it.family && LANE_LABEL[it.family as SourceFamily]) return it.family as SourceFamily;
  const src = it.source_id ? sources.get(it.source_id) : undefined;
  if (src?.family) return src.family;
  for (const [re, fam] of FAMILY_BY_PREFIX) if (it.source_id && re.test(it.source_id)) return fam;
  return 'payers';
}

const ms = (d: string | null | undefined): number | null => (d ? toMs(d.slice(0, 10)) : null);

export function toChange(raw: CwItem, sources: Map<string, Source>): Change {
  const at = ms(raw.effective_on) ?? ms(raw.comment_close_on);
  const certainty: 0 | 1 | 2 = raw.kind === 'expected' ? 2 : raw.kind === 'proposed' || raw.kind === 'meeting' ? 1 : 0;
  const proposed = (raw as { proposed?: Change['proposed'] }).proposed ?? null;
  return {
    ...raw,
    affects: Array.isArray(raw.affects) ? raw.affects : [],
    modules: Array.isArray(raw.modules) ? raw.modules : [],
    family: familyOf(raw as CwItem & { family?: string }, sources),
    at, pub: ms(raw.published_on), close: ms(raw.comment_close_on), certainty,
    proposed, propAt: ms(proposed?.effective_on ?? null),
  };
}

/** Without an app server, the bulletin the simulated check brings stays out of the snapshot until then. */
export const HELD_BACK = /experience-health-medicare-advantage-plan-to-end/;

/** An expected item that a detected one has matched is shown through the detected one. */
export const shown = (raw: CwItem): boolean => !(raw as { confirmed_by?: string | null }).confirmed_by;

/** The list's own rule (GET /api/changes) for an item the stream brings: a publication, effective or comment date inside
 *  the window, or no date at all, and not dismissed. A re-check also updates older bulletins, which stay off the horizon. */
export function within(raw: CwItem, lo: number, hi: number): boolean {
  if (raw.status === 'dismissed') return false;
  const dates = [raw.published_on, raw.effective_on, raw.comment_close_on].map((d) => ms(d ?? null)).filter((t): t is number => t != null);
  return !dates.length || dates.some((t) => t >= lo && t <= hi);
}

/** A 'source' event from the stream: CW sends {status, error, ...}; the table row has last_status and last_error. */
export function toSource(raw: Record<string, unknown>, prev?: Source): Source {
  const out = { ...(prev ?? {}), ...raw } as Source & { status?: string; error?: string | null };
  if (raw.status !== undefined && raw.last_status === undefined) out.last_status = raw.status as Source['last_status'];
  if (raw.error !== undefined && raw.last_error === undefined) out.last_error = raw.error as string | null;
  return out;
}

/** A 'change' event: CW wraps the row ({action, item}); SPEC 5.2 sends the row itself. */
export function changeEvent(data: unknown): { action: string; item: CwItem } | null {
  if (!data || typeof data !== 'object') return null;
  const d = data as { action?: string; item?: CwItem } & Partial<CwItem>;
  if (d.item && typeof d.item === 'object' && d.item.item_id) return { action: d.action ?? 'updated', item: d.item };
  if (d.item_id) return { action: 'new', item: d as CwItem };
  return null;
}

// Impact ---------------------------------------------------------------------------------------------------------------

export interface ImpactView {
  status: 'computed' | 'pending' | 'none';
  /** The counts, each in the group the engines put it in: billed so far, projected, or (null) in scope. */
  rows: { key: string; label: string; value: number; group: 'billed' | 'projected' | null }[];
  /** The repricing figure (one number) when the engines give no split. */
  dollars: number | null;
  /** Dollars already billed and posted, and dollars projected ahead, when the engines split them. */
  posted: number | null;
  forecast: number | null;
  basis: string | null;
  note: string | null;
}

const COUNT_LABEL: Record<string, string> = {
  episodes: 'Maternity episodes', encounters: 'Encounters', accounts: 'Hospital accounts', claims: 'Claims',
  charges: 'Professional charges', diagnoses: 'Diagnoses', deliveries: 'Deliveries', expected_deliveries: 'Expected deliveries',
  charges_with_deleted_codes: 'Charges with deleted codes', charges_after_end: 'Charges after the end date',
  charges_last_90_days: 'Charges in the last 90 days', deleted_codes: 'Codes deleted', added_codes: 'Codes added',
  unmapped_codes: 'Codes without a mapping', findings: 'Episodes to rebill', visits_posted: 'Visits posted',
  visits_forecast: 'Visits to come',
};

const FAMILY_SHORT: Record<string, string> = {
  icd10cm: 'ICD-10-CM', icd10pcs: 'ICD-10-PCS', msdrg: 'MS-DRG', opps: 'OPPS', ipps: 'IPPS', pfs: 'PFS', hcpcs: 'HCPCS', cpt: 'CPT',
  mce: 'MCE', ccmcc: 'CC/MCC', hcc: 'HCC', smm: 'SMM', elixhauser: 'Elixhauser',
};

/** Registry family keys and other internal names that the servers' sentences can carry, in words. */
const PLAIN: Record<string, string> = {
  msdrg_weights: 'MS-DRG weights', msdrg: 'MS-DRG grouper', pricing_ipps: 'IPPS rates', pricing_opps: 'OPPS rates',
  pricing_pfs: 'physician fee schedule', pricing_nc_medicaid_base: 'NC Medicaid base rates', pricing_nc_medicaid_weights: 'NC Medicaid DRG weights',
  icd10cm: 'ICD-10-CM', icd10pcs: 'ICD-10-PCS', ccmcc: 'CC and MCC lists', ahrq_qi: 'AHRQ quality indicators', coding_guideline: 'coding guidelines',
  house_rule: 'house rules', query_practice: 'query practice', query_template: 'query templates', maternity_2027: '2027 maternity',
  cpt_curated: 'curated CPT list', recorded_at: 'the recorded date', crossrecord: 'cross-record', profee: 'professional fees',
};

function dropIds(t: string): string {
  const re = /\bversion ([A-Za-z0-9][\w.-]*) \(/g;
  let out = '', last = 0;
  for (let m = re.exec(t); m; m = re.exec(t)) {
    let depth = 1, i = m.index + m[0].length;
    for (; i < t.length && depth; i++) { if (t[i] === '(') depth++; else if (t[i] === ')') depth--; }
    if (depth) break;
    const id = m[1]!, label = t.slice(m.index + m[0].length, i - 1);
    if (label === id || /^[a-z]/.test(id)) { out += `${t.slice(last, m.index)}version ${label}`; last = i; re.lastIndex = i; }
  }
  return out + t.slice(last);
}

/** A server's sentence with its internal names in words: registry keys, module keys, a version's internal id beside its
 *  label, file paths, the build's agent names. Anything else in snake_case reads as separate words. */
export function plain(text: string | null | undefined): string {
  if (!text) return '';
  let t = text;
  // "No impact calculator is registered for pricing_ipps yet." is the server's way of saying it has no count for it
  if (/^No impact calculator is registered for /.test(t)) return 'No count yet for this kind of change.';
  // "msdrg_weights version CMS-1849-CN (CMS-1849-CN)" and "pricing_opps version opps-cy2027 (CY2027 OPPS (final rule addenda))":
  // the label stays, the internal id goes.
  t = dropIds(t);
  t = t.replace(/\bP0's\b/g, "the population's").replace(/\bP0\b/g, 'the population build');
  // Registry version ids ("icd10cm-fy2027", "ipps-fy2027-cn") and reference case ids ("c2-emergency")
  t = t.replace(/\b(icd10cm|icd10pcs|msdrg|opps|ipps|pfs|hcpcs|cpt|mce|ccmcc|hcc|smm|elixhauser)-([a-z0-9][a-z0-9-]*)\b/g, (_m, fam: string, rest: string) =>
    `${FAMILY_SHORT[fam]} ${rest.replace(/\b(fy|cy)(\d{4})\b/g, (_x, a: string, y: string) => `${a.toUpperCase()}${y}`)
      .replace(/(^|-)cn$/, '$1correction').replace(/(^|-)fr$/, '$1final rule').replace(/-(?=[A-Za-z])|(?<=[A-Za-z])-/g, ' ')}`);
  t = t.replace(/\bc\d-([a-z]+(?:-[a-z]+)*)\b/g, (_m, w: string) => w.replace(/-/g, ' '));
  t = t.replace(/\s*\((?:[a-z]+\.){2,}[a-z0-9]+\)/g, '');
  t = t.replace(/\b(?:ccc|apps|data)\/[\w./-]+/g, 'our reference files');
  t = t.replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, (k) => PLAIN[k] ?? k.replace(/_/g, ' '));
  t = t.replace(/\b(crossrecord|profee)\b/g, (k) => PLAIN[k]!);
  return t;
}

/** A dollar difference with its sign and cents: +$3,404.72. */
export const signedUsd = (x: number): string =>
  `${x < 0 ? '−' : '+'}$${Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** The engines' split of a change's dollars, under whichever names they use: posted (billed so far) and forecast. */
function split(im: Record<string, unknown>, kind: 'posted' | 'forecast'): number | null {
  const keys = kind === 'posted' ? ['dollars_posted', 'posted_dollars', 'billed_dollars', 'dollars_billed', 'posted', 'billed']
    : ['dollars_forecast', 'forecast_dollars', 'projected_dollars', 'dollars_projected', 'forecast', 'projected'];
  for (const k of keys) {
    const v = im[k];
    const n = num(v) ?? (v && typeof v === 'object' ? num((v as Record<string, unknown>).dollars) ?? num((v as Record<string, unknown>).amount) : null);
    if (n != null) return n;
  }
  const d = im.dollars;
  if (d && typeof d === 'object') return num((d as Record<string, unknown>)[kind]) ?? num((d as Record<string, unknown>)[kind === 'posted' ? 'billed' : 'projected']);
  return null;
}

export function impactOf(c: Change): ImpactView {
  const im = (c.impact ?? null) as Record<string, unknown> | null;
  if (!im) return { status: 'none', rows: [], dollars: null, posted: null, forecast: null, basis: null, note: 'No count applies to this change.' };
  const counts = (im.counts && typeof im.counts === 'object' ? im.counts : null) as Record<string, unknown> | null;
  // The engines' grouping of the counts: {billed_so_far: [keys], projected: [keys]}
  const groups = (im.split && typeof im.split === 'object' ? im.split : {}) as Record<string, unknown>;
  const groupOf = (k: string): 'billed' | 'projected' | null =>
    (Array.isArray(groups.billed_so_far) && groups.billed_so_far.includes(k) ? 'billed'
      : Array.isArray(groups.projected) && groups.projected.includes(k) ? 'projected' : null);
  const rows: ImpactView['rows'] = [];
  const add = (k: string, v: unknown) => { if (typeof v === 'number' && Number.isFinite(v)) rows.push({ key: k, label: COUNT_LABEL[k] ?? k.replace(/_/g, ' '), value: v, group: groupOf(k) }); };
  if (counts) for (const [k, v] of Object.entries(counts)) add(k, v);
  else for (const k of ['episodes', 'encounters', 'accounts', 'claims', 'charges']) add(k, im[k]);
  let posted = split(im, 'posted');
  const forecast = split(im, 'forecast');
  // With a forecast block beside it, the top-level dollars are what is posted so far
  if (posted == null && forecast != null && typeof im.forecast === 'object' && num(im.dollars) != null) posted = im.dollars as number;
  const dollars = num(im.dollars) != null && im.dollars !== 0 ? (im.dollars as number) : null;
  const st = String(im.status ?? (rows.length ? 'computed' : 'none'));
  const status: ImpactView['status'] = st === 'pending_engines' ? 'pending' : rows.length || posted != null || forecast != null ? 'computed' : 'none';
  const basis = typeof im.basis === 'string' && !/^forecast/i.test(im.basis) ? plain(im.basis) : null;
  const note = typeof im.note === 'string' ? plain(im.note) : status === 'none' ? 'No count applies to this change.' : null;
  return { status, rows, dollars, posted, forecast, basis, note };
}

/** How much a change touches here, for the thickness of its brick: dollars when the engines priced it (posted and
 *  forecast together), else the encounters, episodes or accounts in its scope; 0 for a change without counts. */
export function exposureOf(c: Change): { dollars: number; volume: number } {
  const v = impactOf(c);
  if (v.status !== 'computed') return { dollars: 0, volume: 0 };
  const dollars = Math.abs(v.posted ?? 0) + Math.abs(v.forecast ?? 0) || Math.abs(v.dollars ?? 0);
  const pick = (k: string) => v.rows.find((r) => r.key === k)?.value ?? 0;
  const volume = Math.max(pick('encounters'), pick('episodes'), pick('accounts'), pick('deliveries'), pick('claims'));
  return { dollars, volume };
}

/** The maternity episodes (or encounters) a change touches, when the engines have counted some. */
export function maternityCount(c: Change): { value: number; what: 'episodes' | 'encounters' } | null {
  if (c.lifecycle_id !== 'cpt-2027-maternity' && !/maternity/i.test(c.title)) return null;
  const v = impactOf(c);
  const ep = v.rows.find((r) => r.key === 'episodes');
  if (ep && ep.value > 0) return { value: ep.value, what: 'episodes' };
  const en = v.rows.find((r) => r.key === 'encounters');
  return en && en.value > 0 ? { value: en.value, what: 'encounters' } : null;
}

export function readinessOf(c: Change): Record<string, boolean> {
  const r = (c.readiness ?? {}) as Record<string, unknown>;
  return Object.fromEntries(READINESS.map(([k]) => [k, r[k] === true]));
}

// The highlighted dates ----------------------------------------------------------------------------------------------------

export interface Highlight {
  date: string;
  title: string;
  /** Lines, each tied to the items that carry it (live ids, fixture ids, then a title pattern). A line can read its
   *  figure from those items' own text. */
  lines: { text: string | ((items: Change[]) => string); ids: string[]; match?: RegExp }[];
  count?: boolean;
}

/** The fee schedule's conversion factor change, as the final rule's own summary states it. */
function pfsLine(items: Change[]): string {
  const text = items.map((c) => `${c.summary ?? ''} ${c.quote ?? ''}`).join(' ');
  const m = text.match(/(\d+(?:\.\d+)?)% for other clinicians/i) ?? text.match(/conversion factor (?:falls|drops|decreases)[^.%]*?(\d+(?:\.\d+)?)%/i);
  const up = text.match(/conversion factor (?:rises|increases)[^.%]*?(\d+(?:\.\d+)?)%/i);
  return m ? `Fee schedule conversion factor falls ${m[1]}%` : up ? `Fee schedule conversion factor rises ${up[1]}%` : 'Physician fee schedule for 2027';
}

/** A line's words, from its items when it reads a figure from them. */
export const lineText = (line: Highlight['lines'][number], items: Change[]): string => (typeof line.text === 'function' ? line.text(items) : line.text);

export const HIGHLIGHTS: Highlight[] = [
  {
    date: '2027-01-01', title: '1 January 2027', count: true,
    lines: [
      { text: 'CPT 2027 and the maternity restructure', ids: ['ama-cpt-2027', 'cw-cpt-2027'], match: /^CPT 2027/ },
      { text: 'NCCI v330r0, no edits for the new codes', ids: ['ncci-ptp-v330r0', 'cw-ncci-2027q1'], match: /NCCI/ },
      { text: 'HCPCS ends G2211', ids: ['seed-hcpcs-g2211-ends-2026'], match: /G2211/ },
      { text: pfsLine, ids: ['fr-2026-22743', 'cw-pfs-cy2027'], match: /physician fee schedule final/i },
    ],
  },
  { date: '2027-03-01', title: '1 March 2027', lines: [{ text: 'QRDA I deadline for 2026 eCQMs', ids: ['seed-qrda-cy2026-deadline', 'cw-qrda-2026'], match: /QRDA/ }] },
  {
    date: '2027-04-01', title: '1 April 2027',
    lines: [{ text: 'ICD-10 update and MS-DRG v44.1', ids: ['cms-icd10-2027-04-01', 'cms-msdrg-v44-1', 'cw-icd10-apr27'], match: /April 2027 ICD-10|v44\.1/ }],
  },
  {
    date: '2027-10-01', title: '1 October 2027',
    lines: [{ text: 'Sepsis-3 code overhaul, proposed', ids: ['nchs-cm-2026-09', 'exp-icd10-fy2028-proposed-tables', 'cw-sepsis-codes-fy28'], match: /Sepsis-3/ }],
  },
];

/** The items behind a highlight line that are on screen, in the order of its ids. */
export function lineItems(line: Highlight['lines'][number], byId: Map<string, Change>, all: Change[], date: number): Change[] {
  const hits = line.ids.map((id) => byId.get(id)).filter((c): c is Change => !!c);
  if (hits.length) return hits;
  return line.match ? all.filter((c) => c.at === date && line.match!.test(c.title)) : [];
}

// Lifecycle ------------------------------------------------------------------------------------------------------------------

export function chainOf(c: Change, all: Change[]): Change[] {
  if (!c.lifecycle_id) return [c];
  return all.filter((x) => x.lifecycle_id === c.lifecycle_id)
    .sort((a, b) => (a.pub ?? a.at ?? 0) - (b.pub ?? b.at ?? 0) || (a.at ?? 0) - (b.at ?? 0));
}

// Rules registry rows as changes for the "Our own rules" lane ---------------------------------------------------------------

interface RegVersion { version: string; version_id: string; status: string; valid_from?: string | null; recorded_at?: string | null; published_on?: string | null; approved_on?: string | null; change_note?: string | null; local?: { deployed_on?: string | null; approved_on?: string | null } | null }
interface RegRule { rule_id: string; kind: string; module: string; title: string; citation: string; versions?: RegVersion[] }

export function ruleChanges(rules: RegRule[], t0: number, t1: number): Change[] {
  const out: Change[] = [];
  for (const r of rules) {
    for (const v of r.versions ?? []) {
      const eff = v.local?.deployed_on ?? v.valid_from;
      const at = ms(eff ?? null);
      if (at == null || at < t0 || at > t1) continue;
      const recorded = ms((v.recorded_at ?? v.published_on ?? null)?.slice(0, 10));
      const kind: ChangeKind = v.status === 'draft' ? 'proposed' : 'final';
      out.push({
        item_id: `rule:${r.rule_id}:${v.version}`, source_id: 'rules-registry', title: `${r.title} (${v.version})`, kind,
        published_on: v.recorded_at?.slice(0, 10) ?? null, effective_on: eff ?? null, comment_close_on: null,
        status: v.status === 'draft' ? 'needs_review' : 'confirmed', affects: [], modules: r.module === 'all' ? [] : [r.module],
        summary: v.change_note ?? '', quote: null, url: null, detected_ts: v.recorded_at ?? '', reviewed_by: null, lifecycle_id: null,
        impact: null, readiness: null, read_by: 'parser',
        family: 'internal', source_name: 'Rules registry', at, pub: recorded, close: null, certainty: v.status === 'draft' ? 1 : 0,
        rule: { rule_id: r.rule_id, version: v.version, version_id: v.version_id, status: v.status },
      });
    }
  }
  return out;
}

// Filters --------------------------------------------------------------------------------------------------------------------

export interface Filters { lanes: Set<SourceFamily>; modules: Set<string>; affects: Set<Affects> }

export const emptyFilters = (): Filters => ({ lanes: new Set(), modules: new Set(), affects: new Set() });
export const filtering = (f: Filters): boolean => f.lanes.size + f.modules.size + f.affects.size > 0;

export function passes(c: Change, f: Filters): boolean {
  if (f.lanes.size && !f.lanes.has(c.family)) return false;
  if (f.modules.size && !c.modules.some((m) => f.modules.has(m))) return false;
  if (f.affects.size && !c.affects.some((a) => f.affects.has(a))) return false;
  return true;
}

/** Changes that count toward "take effect": dated, not dismissed, not an expected event already confirmed. */
export const counts = (c: Change): boolean => c.status !== 'dismissed' && !(c.kind === 'expected' && c.status === 'confirmed') && c.family !== 'internal';

export function dayKey(t: number): string {
  const d = new Date(t);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function startOfDay(t: number = wallNow().getTime()): number {
  const d = new Date(t);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

// Instants -------------------------------------------------------------------------------------------------------------------
// The server writes timestamps as naive wall-clock times in the system's zone (SPEC 3; the kit's systemZone(),
// America/New_York unless the profile says otherwise). Relative times ("checked 4 min ago") must not depend on the
// browser's own zone, so instants are read in that zone, and views show them as clock times through wallOf(). Calendar
// dates (effective, published) stay calendar dates.

function nyOffset(utc: number): number {
  const p = zoneParts(utc);
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(utc / 1000) * 1000;
}

/** A server timestamp ("2026-12-14T21:33:22", New York time) as an instant in ms. */
export function instant(ts: string | null | undefined): number | null {
  if (!ts) return null;
  if (/[zZ]|[+-]\d{2}:?\d{2}$/.test(ts)) return new Date(ts).getTime();
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(ts);
  if (!m) return null;
  const wall = Date.UTC(+m[1]!, +m[2]! - 1, +m[3]!, +(m[4] ?? 0), +(m[5] ?? 0), +(m[6] ?? 0));
  let t = wall - nyOffset(wall);
  t = wall - nyOffset(t);
  return t;
}

/** An instant as the server writes it: the system zone's wall-clock time without a zone. */
export function nyStamp(t: number = Date.now()): string {
  const p = zoneParts(t), d2 = (n: number) => String(n).padStart(2, '0');
  return `${p.year}-${d2(p.month)}-${d2(p.day)}T${d2(p.hour)}:${d2(p.minute)}:${d2(p.second)}`;
}
