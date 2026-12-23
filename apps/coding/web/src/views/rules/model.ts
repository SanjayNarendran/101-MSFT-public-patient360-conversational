// The rules view's data: versions of code sets and tables (GET /api/versions), rules with their versions (GET /api/rules),
// both with their two clocks, plus the FY2028 proposals the change watch has found (GET /api/changes). Without an app
// server the registry comes from registry.json, written by make_data.py from the same routes.

import { api, type CwItem, type Rule, type RuleVersion, type Version } from '../../api';
import { fmtDate, toMs } from '../../kit';
import { plain } from '../changes/model';
import { viewSnapshot } from '../snapshots';

export const DAY = 864e5;

export interface Clocks {
  version_id: string; label: string; family: string; valid_from: string | null; valid_to: string | null; published_on: string | null;
  recorded_at: string | null; superseded_at: string | null; approved_on: string | null; deployed_on: string | null;
  source_url?: string | null; source_sha256?: string | null; notes?: string | null;
  local?: { tracked?: boolean; approved_on?: string | null; approved_by?: string | null; deployed_on?: string | null; deployed_by?: string | null; notes?: string | null } | null;
  superseded_by?: string[];
}

/** One bar on the history: a code-set version, a rule version, or a proposal the change watch found. */
export interface Bar {
  id: string;
  lane: string;
  label: string;
  title: string;
  from: number | null;
  to: number | null;
  kind: 'version' | 'rule' | 'proposal' | 'group';
  clocks: Clocks | null;
  version?: Version;
  rule?: Rule;
  rv?: RuleVersion & Partial<Clocks>;
  change?: CwItem;
  /** A group bar's rule versions: every rule of a merged lane valid over the same window. */
  members?: Bar[];
  /** A summary bar's notches: the days new versions start. */
  notches?: number[];
  /** Set by the layout: which row of its lane. */
  row?: number;
}

export interface Lane {
  id: string; label: string; sub?: string; group: string; families?: string[]; rules?: string[]; payer?: boolean;
  /** Rules whose id matches, when no lane names them. */
  match?: RegExp;
  /** What a bar of several rules is called; such a lane merges the rule versions that share a validity window. */
  noun?: string;
  /** A lane shown only while its group is open (expand), or only while it is closed (summary: one row for the group). */
  expand?: string;
  summary?: string;
  /** Prefixes for the bars of a lane that holds several lists: family to name. */
  prefix?: Record<string, string>;
}

/** The groups that fold into a single summary lane until they're opened. */
export const FOLDS: Record<string, string> = { guidelines: 'Guideline rules', coding: 'Coding and clinical rules' };

export const LANES: Lane[] = [
  { id: 'icd10cm', label: 'ICD-10-CM', sub: 'diagnoses', group: 'Code sets', families: ['icd10cm'] },
  { id: 'icd10pcs', label: 'ICD-10-PCS', sub: 'procedures', group: 'Code sets', families: ['icd10pcs'] },
  { id: 'cpt', label: 'CPT', sub: 'AMA', group: 'Code sets', families: ['cpt'] },
  { id: 'hcpcs', label: 'HCPCS', sub: 'quarterly', group: 'Code sets', families: ['hcpcs'] },
  { id: 'msdrg', label: 'MS-DRG grouper', group: 'Grouping and payment', families: ['msdrg'] },
  { id: 'msdrg_weights', label: 'DRG weights', sub: 'Table 5', group: 'Grouping and payment', families: ['msdrg_weights'] },
  { id: 'ccmcc', label: 'CC and MCC lists', group: 'Grouping and payment', families: ['ccmcc'] },
  { id: 'mce', label: 'Code editor', sub: 'MCE', group: 'Grouping and payment', families: ['mce'] },
  { id: 'pricing_ipps', label: 'IPPS rates', group: 'Grouping and payment', families: ['pricing_ipps'] },
  { id: 'pricing_pfs', label: 'Fee schedule', sub: 'physicians', group: 'Grouping and payment', families: ['pricing_pfs'] },
  { id: 'nc_medicaid', label: 'NC Medicaid DRG', group: 'Grouping and payment', families: ['pricing_nc_medicaid_base', 'pricing_nc_medicaid_weights'] },
  { id: 'lists', label: 'Risk and quality lists', sub: 'HCC · Elixhauser · SMM', group: 'Grouping and payment', families: ['hcc', 'elixhauser', 'smm'],
    prefix: { hcc: 'HCC', elixhauser: 'Elixhauser', smm: 'SMM' } },
  { id: 'r:guidelines', label: 'Guideline rules', sub: 'II.H · IV.H · I.A.19 · more', group: 'Guidelines and rules', summary: 'guidelines', noun: 'guideline rules' },
  { id: 'r:GL-UNCERTAIN-INPATIENT', label: 'II.H', sub: 'Uncertain, inpatient', group: 'Guidelines and rules', rules: ['GL-UNCERTAIN-INPATIENT'], expand: 'guidelines' },
  { id: 'r:GL-UNCERTAIN-OUTPATIENT', label: 'IV.H', sub: 'Uncertain, outpatient', group: 'Guidelines and rules', rules: ['GL-UNCERTAIN-OUTPATIENT'], expand: 'guidelines' },
  { id: 'r:GL-PROVIDER-DOCUMENTATION', label: 'I.A.19', sub: 'Provider documentation', group: 'Guidelines and rules', rules: ['GL-PROVIDER-DOCUMENTATION'], expand: 'guidelines' },
  { id: 'r:GL-CH15-IN-CHILDBIRTH', label: 'I.C.15.a.3', sub: 'Childbirth codes', group: 'Guidelines and rules', rules: ['GL-CH15-IN-CHILDBIRTH'], expand: 'guidelines' },
  { id: 'r:other', label: 'Other guideline rules', sub: 'chapters · POA · more', group: 'Guidelines and rules', match: /^(GL-|CODESET-|OUTPATIENT-)/, noun: 'guideline rules', expand: 'guidelines' },
  { id: 'r:QUERY-TEMPLATE', label: 'Query template', sub: 'AHIMA/ACDIS 2026', group: 'Guidelines and rules', rules: ['QUERY-TEMPLATE'], expand: 'guidelines' },
  { id: 'r:clinical', label: 'E/M and signals', sub: 'quality · status · edits', group: 'Coding and clinical rules', summary: 'coding', noun: 'rules' },
  { id: 'r:coding', label: 'E/M, edits, pricing', sub: 'E/M · NCCI · CPT 2027', group: 'Coding and clinical rules', match: /^(EM-|NCCI-|PRICING-|CPT20)/, noun: 'rules', expand: 'coding' },
  { id: 'r:signals', label: 'Clinical signals', sub: 'criteria behind findings', group: 'Coding and clinical rules', match: /^SIG-/, noun: 'signals', expand: 'coding' },
  { id: 'r:quality', label: 'Quality and status', sub: 'Measures · Status', group: 'Coding and clinical rules', match: /^(ECQM-|PSI-|HCC-|VITAL-|XREC-|STATUS-)/, noun: 'rules', expand: 'coding' },
  { id: 'payers', label: 'Payer policies', group: 'Payer policies', payer: true, noun: 'payer policies' },
];

/** The guideline rules the view names, with the section each cites. */
export const GUIDELINES: { rule: string; section: string }[] = [
  { rule: 'GL-UNCERTAIN-INPATIENT', section: 'II.H' },
  { rule: 'GL-UNCERTAIN-OUTPATIENT', section: 'IV.H' },
  { rule: 'GL-PROVIDER-DOCUMENTATION', section: 'I.A.19' },
  { rule: 'GL-CH15-IN-CHILDBIRTH', section: 'I.C.15.a.3' },
  { rule: 'QUERY-TEMPLATE', section: 'AHIMA/ACDIS' },
];

/** Proposals the change watch found, by lane, from their titles and ids. */
const PROPOSAL_LANE: [RegExp, string[]][] = [
  [/sepsis|diagnosis code|icd10-oct|icd-10|icd10/i, ['icd10cm']],
  [/ms-?drg/i, ['msdrg']],
  [/ipps-final|ipps final|ipps-proposed|ipps proposed|IPPS/, ['msdrg_weights', 'pricing_ipps']],
  [/hcpcs/i, ['hcpcs']],
  [/cpt|cat3|pla-/i, ['cpt']],
  [/pfs|physician fee schedule/i, ['pricing_pfs']],
];

const d = (s: string | null | undefined): number | null => (s ? toMs(s.slice(0, 10)) : null);

export interface Registry {
  versions: (Version & Clocks)[];
  rules: Rule[];
  details: Record<string, Rule>;
  diffs: Record<string, Record<string, unknown>>;
  live: boolean;
}

/** Load the registry live, or from the snapshot when there's no app server. */
export async function loadRegistry(): Promise<Registry> {
  if (api.state.mode === 'live') {
    try {
      const [v, r] = await Promise.all([liveJson<{ versions: (Version & Clocks)[] }>('versions'), liveJson<{ rules: Rule[] }>('rules')]);
      if (!v.versions?.length) throw new Error('no versions');
      return { versions: v.versions, rules: r.rules ?? [], details: {}, diffs: {}, live: true };
    } catch { /* the snapshot below, tagged as fixture data */ }
  }
  const snap = await viewSnapshot('rules/registry') as {
    versions: { versions: (Version & Clocks)[] }; rules: { rules: Rule[] }; details: Record<string, Rule>; diffs: Record<string, Record<string, unknown>>;
  };
  return { versions: snap.versions.versions, rules: snap.rules.rules, details: snap.details, diffs: snap.diffs, live: false };
}

export async function ruleDetail(reg: Registry, id: string): Promise<Rule | null> {
  if (reg.details[id]) return reg.details[id]!;
  if (!reg.live) return null;
  try { const r = await liveJson<Rule>(`rules/${encodeURIComponent(id)}`); reg.details[id] = r; return r; } catch { return null; }
}

export async function ruleDiff(reg: Registry, id: string, a?: string, b?: string): Promise<Record<string, unknown> | null> {
  const key = `${id}:${a ?? ''}:${b ?? ''}`;
  if (reg.diffs[key]) return reg.diffs[key]!;
  if (!a && !b && reg.diffs[id]) return reg.diffs[id]!;
  if (!reg.live) return null;
  try {
    const qs = a && b ? `?${new URLSearchParams({ a, b })}` : '';
    const r = await getJson(`rules/${encodeURIComponent(id)}/diff${qs}`);
    reg.diffs[key] = r;
    return r;
  } catch { return null; }
}

/** GET /api/rules/impact for a rule version or for a code-set version. */
export async function impact(reg: Registry, q: { rule_id?: string; version?: string; version_id?: string }): Promise<Record<string, unknown> | null> {
  if (!reg.live) return null;
  const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]).toString();
  try { return await getJson(`rules/impact?${qs}`); } catch { return null; }
}

/** Encounters discharged in a window, when the population is built (GET /api/encounters). */
export async function encountersIn(reg: Registry, from: string, to: string): Promise<{ csn: string; hospital_id?: string; discharge_ts?: string | null }[]> {
  if (!reg.live) return [];
  try {
    const rows = await api.encounters({ from, to });
    return rows.filter((r) => r.discharge_ts && r.discharge_ts.slice(0, 10) >= from && r.discharge_ts.slice(0, 10) <= to && (r.setting === 'inpatient' || r.setting === 'obstetric_inpatient'));
  } catch { return []; }
}

async function getJson(path: string): Promise<Record<string, unknown>> {
  return liveJson(path);
}

/** GET from the app server, never falling back to fixture data: a figure on screen is the server's, or it waits. */
export async function liveJson<T = Record<string, unknown>>(path: string): Promise<T> {
  const r = await fetch(new URL(path, api.state.base).href, { headers: { accept: 'application/json' } });
  if (!r.ok || r.headers.get('x-ccc-offline')) throw new Error(`${path.split('?')[0]} answered ${r.status}`);
  return (await r.json()) as T;
}

// The October correction ------------------------------------------------------------------------------------------------------

export interface CorrAccount {
  csn: string | null; account: string; hospital: string; drg: string; payer: string; discharge: string; priced_on: string | null;
  reproduce: number; reprice: number; delta: number;
}

/** The FY2027 correction's accounts and dollars, as the app server computes them (ccc.reconcile.impact.fy2027_correction):
 *  the total from GET /api/rules/impact, the days and accounts from the correction block of GET /api/river. */
export interface Correction {
  live: boolean;
  available: boolean;
  message: string | null;
  count: number;
  amount: number;
  basis: string;
  eligibility: string;
  window: { from: string; to: string; deployed_on: string | null } | null;
  days: { day: string; count: number; amount: number }[];
  hospitals: { id: string; name: string; count: number; reproduce: number; reprice: number; delta: number }[];
  totals: { reproduce: number; reprice: number } | null;
  accounts: CorrAccount[];
  names: Record<string, string>;
}

const cents = (x: number) => Math.round(x * 100);

export function correctionFrom(im: Record<string, unknown> | null, block: Record<string, unknown> | null,
  hospitals: { hospital_id: string; short?: string; name?: string }[], live: boolean): Correction {
  const names = Object.fromEntries(hospitals.map((x) => [x.hospital_id, x.short ?? x.name ?? x.hospital_id]));
  const cols = (block?.claims_columns as string[] | undefined) ?? null;
  const raw = ((block?.claims as unknown[]) ?? []).map((r) => (cols && Array.isArray(r) ? Object.fromEntries(cols.map((k, i) => [k, r[i]])) : r) as Record<string, unknown>);
  const accounts: CorrAccount[] = raw.map((c) => ({
    csn: (c.csn as string) ?? null, account: String(c.hsp_account_id ?? ''), hospital: String(c.hospital_id ?? ''), drg: String(c.drg ?? ''),
    payer: String(c.payer_id ?? ''), discharge: String(c.discharge ?? '').slice(0, 10), priced_on: c.priced_on ? String(c.priced_on).slice(0, 10) : null,
    reproduce: Number(c.reproduce ?? 0), reprice: Number(c.reprice ?? 0), delta: Number(c.delta ?? 0),
  }));
  const byH = new Map<string, { n: number; a: number; b: number; d: number }>();
  for (const a of accounts) {
    const x = byH.get(a.hospital) ?? { n: 0, a: 0, b: 0, d: 0 };
    x.n++; x.a += cents(a.reproduce); x.b += cents(a.reprice); x.d += cents(a.delta);
    byH.set(a.hospital, x);
  }
  const days = ((block?.receipts as { id: string; amount: number; count: number }[]) ?? []).map((r) => ({ day: String(r.id).slice(0, 10), count: Number(r.count ?? 0), amount: Number(r.amount ?? 0) }));
  const ok = !!im && im.available !== false && typeof im.count === 'number';
  const w = ((ok ? im!.window : block?.window) ?? null) as Correction['window'];
  return {
    live,
    available: ok || accounts.length > 0,
    message: ok ? null : String(im?.message ?? (live ? 'The app server has no figure for the correction yet.' : 'No snapshot of the correction.')),
    count: ok ? Number(im!.count) : Number(block?.count ?? accounts.length),
    amount: ok ? Number(im!.amount ?? 0) : Number(block?.amount ?? 0),
    basis: String((ok ? im!.basis : block?.basis) ?? ''),
    eligibility: String((ok ? im!.eligibility : block?.eligibility) ?? ''),
    window: w,
    days,
    hospitals: [...byH.entries()].map(([id, x]) => ({ id, name: names[id] ?? id, count: x.n, reproduce: x.a / 100, reprice: x.b / 100, delta: x.d / 100 }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)),
    totals: accounts.length ? { reproduce: accounts.reduce((s, a) => s + cents(a.reproduce), 0) / 100, reprice: accounts.reduce((s, a) => s + cents(a.reprice), 0) / 100 } : null,
    accounts,
    names,
  };
}

/** Live: the three routes, each allowed to fail on its own. Without a server: correction.json, the same routes' answers. */
export async function loadCorrection(): Promise<Correction> {
  if (api.state.mode === 'live') {
    const [im, river, prof] = await Promise.all([
      liveJson('rules/impact?version_id=CMS-1849-CN').catch(() => null),
      liveJson<{ as_of?: Record<string, unknown> }>('river?measure=count').catch(() => null),
      liveJson<{ hospitals?: { hospital_id: string; short?: string; name?: string }[] }>('profile').catch(() => null),
    ]);
    return correctionFrom(im, river?.as_of ?? null, prof?.hospitals ?? [], true);
  }
  const snap = await viewSnapshot('rules/correction') as {
    impact: Record<string, unknown>; as_of: Record<string, unknown>; hospitals: { hospital_id: string; short?: string; name?: string }[];
  };
  return correctionFrom(snap.impact, snap.as_of, snap.hospitals, false);
}

/** The worked example's dates, from the registry: the final rule and the correction as published, the day both apply,
 *  and the day the correction was deployed here. */
export interface StoryDates { final: string | null; correction: string | null; effective: string | null; deployed: string | null }

export function storyDates(reg: Registry, c?: Correction | null): StoryDates {
  const fr = reg.versions.find((v) => v.version_id === 'CMS-1849-FR');
  const cn = reg.versions.find((v) => v.version_id === 'CMS-1849-CN');
  return {
    final: fr?.published_on ?? null,
    correction: cn?.published_on ?? null,
    effective: cn?.valid_from ?? null,
    deployed: deployedOn(cn ?? null) ?? c?.window?.deployed_on ?? null,
  };
}

/** Every bar, by lane. */
export function bars(reg: Registry, changes: CwItem[], domain: [number, number]): Bar[] {
  const out: Bar[] = [];
  const famLane = new Map<string, string>();
  for (const l of LANES) for (const f of l.families ?? []) famLane.set(f, l.id);
  for (const v of reg.versions) {
    const lane = famLane.get(v.family);
    if (!lane) continue;
    const pre = LANES.find((l) => l.id === lane)?.prefix?.[v.family];
    // Dates in a label read as dates ("SMM CDC 2026-11-06" → "SMM CDC 6 Nov 2026")
    const named = v.label.replace(/\b(\d{4}-\d{2}-\d{2})\b/g, (m) => fmtDate(m));
    const label = pre && !named.toLowerCase().includes(pre.toLowerCase()) ? `${pre} ${named}` : named;
    out.push({ id: `v:${v.version_id}`, lane, label, title: plain(v.notes) || label, from: d(v.valid_from), to: d(v.valid_to), kind: 'version', clocks: v, version: v });
  }
  const ruleLane = new Map<string, string>();
  for (const l of LANES) for (const r of l.rules ?? []) ruleLane.set(r, l.id);
  const laneOf = (r: Rule): Lane | undefined => {
    const id = ruleLane.get(r.rule_id) ?? (r.kind === 'payer_policy' ? 'payers' : LANES.find((l) => !l.summary && l.match?.test(r.rule_id))?.id);
    return LANES.find((l) => l.id === id);
  };
  const merged = new Map<string, Bar[]>();
  for (const r of reg.rules) {
    const lane = laneOf(r);
    if (!lane) continue;
    for (const rv of (r.versions ?? []) as (RuleVersion & Partial<Clocks>)[]) {
      const clocks = { ...rv, version_id: rv.version_id, label: rv.version, family: rv.family ?? '' } as unknown as Clocks;
      const b: Bar = { id: `r:${r.rule_id}:${rv.version}`, lane: lane.id, label: lane.noun ? r.title : `${rv.version}`, title: r.title,
        from: d(rv.valid_from), to: d(rv.valid_to), kind: 'rule', clocks, rule: r, rv };
      if (!lane.noun) { out.push(b); continue; }
      // Merged lanes: one bar per validity window (anything older than the axis starts at its left edge).
      const from = b.from == null ? null : Math.max(b.from, domain[0]);
      const key = `${lane.id}|${from}|${b.to}`;
      merged.set(key, [...(merged.get(key) ?? []), b]);
    }
  }
  for (const [key, list] of merged) {
    const lane = LANES.find((l) => l.id === key.split('|')[0])!;
    if (list.length === 1) { out.push(list[0]!); continue; }
    list.sort((a, b) => a.title.localeCompare(b.title));
    const same = (k: keyof Clocks) => list.every((m) => (m.clocks?.[k] ?? null) === (list[0]!.clocks?.[k] ?? null));
    const shared = same('recorded_at') && same('superseded_at') && same('published_on') ? list[0]!.clocks : null;
    out.push({ id: `g:${key}`, lane: lane.id, label: `${list.length} ${lane.noun}`, title: list.map((m) => m.title).join(' · '),
      from: list[0]!.from, to: list[0]!.to, kind: 'group', clocks: shared, members: list });
  }
  // Summary lanes: one bar for a folded group, from its first version on the axis, with a notch wherever versions start.
  for (const sl of LANES.filter((l) => l.summary)) {
    const lanes = new Set(LANES.filter((l) => l.expand === sl.summary).map((l) => l.id));
    const members = out.flatMap((b) => (lanes.has(b.lane) ? (b.kind === 'group' ? b.members ?? [] : b.kind === 'rule' ? [b] : []) : []));
    if (!members.length) continue;
    const froms = members.map((m) => (m.from == null ? domain[0] : Math.max(m.from, domain[0])));
    const notches = [...new Set(froms.filter((t) => t > domain[0]))].sort((a, b) => a - b);
    const rules = new Set(members.map((m) => m.rule?.rule_id));
    out.push({ id: `s:${sl.summary}`, lane: sl.id, label: `${rules.size} ${sl.noun} · ${members.length} versions`, title: FOLDS[sl.summary!] ?? sl.label,
      from: Math.min(...froms), to: null, kind: 'group', clocks: null, members, notches });
  }
  // FY2028 and later proposals, where the registry has nothing recorded yet: one bar per lane and start date, on the
  // dates each family changes (1 October for the fiscal-year sets, 1 January for CPT and the fee schedule, quarters for
  // HCPCS), the firmest kind winning (proposed over a meeting over an expected event).
  const lastFrom = new Map<string, number>();
  for (const b of out) if (b.from != null) lastFrom.set(b.lane, Math.max(lastFrom.get(b.lane) ?? -Infinity, b.from));
  const rank = (k: string) => (k === 'proposed' ? 0 : k === 'meeting' ? 1 : 2);
  const found = new Map<string, Bar>();
  for (const c of changes) {
    if (!c.effective_on || !['proposed', 'expected', 'meeting'].includes(c.kind) || c.status === 'dismissed' || (c as { confirmed_by?: string | null }).confirmed_by) continue;
    const at = d(c.effective_on)!;
    if (at < toMs('2027-04-01') || at > domain[1]) continue;
    const md = c.effective_on.slice(5, 10);
    const text = `${c.item_id} ${c.title}`;
    const hit = PROPOSAL_LANE.find(([re]) => re.test(text));
    if (!hit) continue;
    for (const lane of hit[1]) {
      const ok = lane === 'hcpcs' ? ['01-01', '04-01', '07-01', '10-01'].includes(md)
        : lane === 'cpt' || lane === 'pricing_pfs' ? md === '01-01'
        : lane === 'icd10cm' || lane === 'msdrg' ? md === '10-01' || md === '04-01' : md === '10-01';
      if (!ok || at <= (lastFrom.get(lane) ?? -Infinity)) continue;
      const key = `${lane}:${at}`;
      const prev = found.get(key);
      if (prev && rank(prev.change!.kind) <= rank(c.kind)) continue;
      const end = Math.min(domain[1], at + (lane === 'hcpcs' ? 91 : md === '04-01' ? 183 : 365) * DAY);
      found.set(key, { id: `p:${lane}:${c.item_id}`, lane, label: proposalLabel(c, lane), title: c.title, from: at, to: end, kind: 'proposal', clocks: null, change: c });
    }
  }
  out.push(...found.values());
  return out;
}

function proposalLabel(c: CwItem, lane: string): string {
  const y = Number((c.effective_on ?? '').slice(0, 4));
  const fy = (c.effective_on ?? '').slice(5, 7) >= '10' ? y + 1 : y;
  const april = (c.effective_on ?? '').slice(5, 7) === '04';
  if (lane === 'msdrg') return april ? `v${45 + (fy - 2028)}.1, expected` : `v${45 + (fy - 2028)}, ${c.kind === 'expected' ? 'expected' : 'proposed'}`;
  if (lane === 'icd10cm') return `FY${fy}${april ? ' April' : ''}, ${c.kind === 'expected' ? 'expected' : 'proposed'}`;
  if (lane === 'hcpcs') return `${['Jan', 'Apr', 'Jul', 'Oct'][Math.floor((Number((c.effective_on ?? '').slice(5, 7)) - 1) / 3)]} ${y}`;
  if (lane === 'msdrg_weights' || lane === 'pricing_ipps') return `FY${fy}, expected`;
  if (lane === 'pricing_pfs' || lane === 'cpt') return `CY${y}, expected`;
  return c.kind === 'expected' ? 'expected' : 'proposed';
}

/** Pack a lane's bars into rows so none overlap. Superseded versions sit above the ones that replaced them. */
export function pack(list: Bar[], end: number): number {
  const rows: number[] = [];
  const sorted = list.slice().sort((a, b) => (a.from ?? 0) - (b.from ?? 0) || recorded(a) - recorded(b));
  for (const b of sorted) {
    const s = b.from ?? 0, e = b.to ?? end;
    let r = rows.findIndex((x) => x <= s);
    if (r < 0) { r = rows.length; rows.push(e); } else rows[r] = e;
    b.row = r;
  }
  return Math.max(1, rows.length);
}

export const recorded = (b: Bar): number => (b.clocks?.recorded_at ? toMs(b.clocks.recorded_at.slice(0, 10)) : b.from ?? 0);
export const dateOf = (s: string | null | undefined): number | null => d(s ?? null);
export const deployedOn = (c: Clocks | null): string | null => c?.local?.deployed_on ?? c?.deployed_on ?? null;
export const approvedOn = (c: Clocks | null): string | null => c?.local?.approved_on ?? c?.approved_on ?? null;

/** The version this one replaced locally: same family, valid on the same day, superseded when this was recorded. */
export function predecessor(b: Bar, all: Bar[]): Bar | null {
  if (b.kind !== 'version' || !b.clocks?.recorded_at) return null;
  return all.find((x) => x !== b && x.kind === 'version' && x.lane === b.lane && x.from === b.from && x.clocks?.superseded_at
    && x.clocks.superseded_at.slice(0, 10) === b.clocks!.recorded_at!.slice(0, 10)) ?? null;
}
