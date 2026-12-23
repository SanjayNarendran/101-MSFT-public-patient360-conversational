// The scene's data: the gap river (GET /api/river, SPEC 5.2) normalized into one model the stage, the rail and the panel
// share. A payload may carry every measure at once (nodes[].values, links[].values, measures{}); a plain SPEC payload
// carries one, and the others merge in as they are fetched. Fields the scene can use when present: setting at_risk,
// leak types, by_setting, by_hospital, encounters, more, up and down (a leak's dollars both ways on one link), the no_doc
// leak's if_answered (conditional, never in a total), the top-level encounters, with_findings and with_quality_findings,
// and the top-level as_of block for the FY2027 weight correction.

import type { HeadlinePart, ReceiptRef } from '../../kit';
import type { Receipt, River, RiverLink, RiverMeasure, RiverNode, Version } from '../../api';

export type Measure = RiverMeasure;
export type Dir = 'up' | 'down' | 'neutral';
export const MEASURES: Measure[] = ['count', 'dollars', 'quality'];
export type Vals = Record<Measure, number>;
export const zero = (): Vals => ({ count: 0, dollars: 0, quality: 0 });

export const STAGES = ['evidence', 'documented', 'coded', 'reported'] as const;
export type StageId = (typeof STAGES)[number];

export interface SettingM { id: string; label: string; total: Vals; atRisk: Vals; approx: boolean }
export interface PartM { leak: string; dir: Dir; v: Vals; bySetting: Record<Measure, Record<string, number>> }
/** What a payer review could take from a claim the corrections leave unchanged (c1: the Sepsis-3 review). */
export interface DefenseM {
  atRisk: number; billed: { drg: string; price: number }; ifDenied: { drg: string; price: number };
  ifDeniedWithCodes: { drg: string; price: number } | null; policy: string;
}
export interface EncounterM {
  csn: string; caseId: string | null; reference: boolean; leak: string; dir: Dir; setting: string; hospitalId: string;
  hospital: string; payerId: string; discharge: string; summary: string; change: string | null; v: Vals;
  /** Dollars at risk under a payer review (E1's dollars_at_risk), when the finding is worth $0 today. */
  atRisk: number | null; defense: DefenseM | null;
  /** Each finding's share of that review, with dollars in it: the receipt for atRisk. */
  attribution: { code: string; dollars: number; effect: string }[];
}
/** What a leak's open queries would add if providers confirm them (the no_doc node's if_answered): conditional, so it is
 * drawn apart and never counted in a total, a gate or a share. */
export interface IfAnsweredM {
  amount: number; queries: number; openQueries: number; bySetting: Record<string, number>; receipts: { id: string; amount: number; queries: number }[];
  note: string;
}
export interface LeakM {
  id: string; label: string; from: StageId; types: string[]; description: string; dominant: Dir; side: 'above' | 'below';
  parts: PartM[]; total: Vals; byHospital: Record<Measure, Record<string, number>>; encounters: EncounterM[]; more: Vals | null;
  /** A leak of missing documentation: its gap waits on a query, so it is hatched blue in every measure. */
  query: boolean;
  ifAnswered: IfAnsweredM | null;
}
export interface StageM { id: StageId; label: string; v: Vals }
export interface AsOfClaim {
  csn: string; hospitalId: string; hospital: string; payerId: string; drg: string; title: string; discharge: string; pricedOn: string;
  reproduce: number; reprice: number; delta: number; wFr: number; wCn: number;
}
export interface AsOfM {
  label: string; summary: string; claims: AsOfClaim[];
  rule: { family: string; reproduce: string; reprice: string; publishedFr: string; publishedCn: string; effective: string; deployedCn: string };
  note: string;
}
export interface RiverModel {
  measures: Set<Measure>;
  settings: SettingM[];
  stages: StageM[];
  leaks: LeakM[];
  hospitals: Map<string, string>;
  headline: Partial<Record<Measure, HeadlinePart[]>>;
  receipts: Partial<Record<Measure, Receipt[]>>;
  units: Partial<Record<Measure, string>>;
  window: { from: string; to: string };
  asOf: AsOfM | null;
  tags: string[];
  /** Every encounter in the river, those with an open finding, and those whose findings move a quality measure entry. */
  encounters: number | null;
  withFindings: number | null;
  withQuality: number | null;
  /** The hospital the river is for (hospital=), or null for the whole system. */
  hospital: string | null;
}

const SETTING_ORDER = ['inpatient', 'observation', 'emergency', 'outpatient_surgery', 'clinic', 'births', 'obstetric_inpatient', 'newborn'];
const LEAK_LABEL: Record<string, string> = {
  no_doc: 'No provider documentation', not_coded: 'Documented, not coded', vague: 'Too vague', unsupported: 'Coded without support',
  invalid: 'Invalid for the date or setting', level: 'Visit level', status: 'Inpatient or observation', poa: 'Wrong POA', mismatch: 'Record mismatch',
};
/** What each leak is, in a sentence, for rivers whose leak nodes don't describe themselves. */
const LEAK_TEXT: Record<string, string> = {
  no_doc: 'Clinical indicators with no provider statement. A query asks the provider, and the code waits for the answer.',
  not_coded: 'A provider documented the condition in a signed note, or a chronic condition from an earlier visit; the final codes leave it out.',
  vague: 'The signed note is specific; the code is unspecified.',
  unsupported: 'A code with no provider documentation behind it, or one that fails the payer\'s clinical criteria.',
  invalid: 'A code the date, the setting, a claim edit or the sequencing rules don\'t allow.',
  level: 'An emergency or office visit level the documented decision making doesn\'t support, higher or lower.',
  status: 'An inpatient or observation status the two-midnight rule doesn\'t support, either way.',
  poa: 'A present-on-admission flag the record contradicts. It moves safety measures more than payment.',
  mismatch: 'The claim, the quality data, the birth certificate or the problem list disagree.',
};
/** Finding types of missing documentation: their gap waits on a provider's answer to a query. */
const QUERY_TYPES = ['missing_documentation', 'query_open'];

/** The finding types (SPEC section 4) behind each leak, for rivers whose leak nodes don't list theirs. */
const LEAK_TYPES: Record<string, string[]> = {
  no_doc: ['missing_documentation', 'query_open'], not_coded: ['documented_not_coded', 'hcc_gap'], vague: ['too_vague'],
  unsupported: ['coded_unsupported'], invalid: ['invalid_for_date', 'invalid_for_setting', 'edit_failure', 'sequencing'],
  level: ['level'], status: ['status'], poa: ['poa'], mismatch: ['record_mismatch'],
};

const num = (x: unknown): number => (typeof x === 'number' && Number.isFinite(x) ? x : 0);
const asDir = (x: unknown): Dir => (x === 'up' || x === 'down' ? x : 'neutral');

function valsOf(o: { value: number; values?: unknown }, measure: Measure): Partial<Vals> {
  const v = o.values as Partial<Vals> | undefined;
  if (v && typeof v === 'object') return { count: num(v.count), dollars: num(v.dollars), quality: num(v.quality) };
  return { [measure]: num(o.value) };
}

function measuresIn(r: River): Measure[] {
  const n = r.nodes.find((x) => x.values && typeof x.values === 'object');
  return n ? MEASURES.filter((m) => m in (n.values as object)) : [r.measure];
}

function stageOf(id: string, nodes: Map<string, RiverNode>): StageId {
  const st = nodes.get(id)?.stage as string | undefined;
  return (STAGES as readonly string[]).includes(st ?? '') ? (st as StageId) : 'coded';
}

/** Build the model from a payload. */
/** names: hospital names by id (from the profile) for rivers that carry only ids. */
export function fromRiver(r: River, names?: Map<string, string>): RiverModel {
  const m: RiverModel = {
    measures: new Set(), settings: [], stages: [], leaks: [], hospitals: new Map(names), headline: {}, receipts: {}, units: {},
    window: { from: r.window?.from ?? '2025-10-01', to: r.window?.to ?? '' }, asOf: null, tags: (r.tags as string[] | undefined) ?? ['Simulated'],
    encounters: null, withFindings: null, withQuality: null,
    hospital: typeof (r.filters as Record<string, unknown> | undefined)?.hospital === 'string' ? (r.filters as Record<string, string>).hospital! : null,
  };
  for (const h of (r.hospitals as { hospital_id: string; short: string }[] | undefined) ?? []) m.hospitals.set(h.hospital_id, h.short);
  merge(m, r);
  m.asOf = parseAsOf(r.as_of, m.hospitals);
  return m;
}

/** Add one payload's measure (or all of its measures) to the model. */
export function merge(m: RiverModel, r: River): RiverModel {
  const list = measuresIn(r);
  const byId = new Map(r.nodes.map((n) => [n.id, n]));
  const settings = r.nodes.filter((n) => n.stage === 'setting').sort((a, b) => idx(SETTING_ORDER, a.id) - idx(SETTING_ORDER, b.id));
  const leakNodes = r.nodes.filter((n) => n.stage === 'leak');
  const into = (target: string) => r.links.filter((l) => l.target === target);
  const top = r as Record<string, unknown>;
  if (typeof top.encounters === 'number') m.encounters = top.encounters;
  if (typeof top.with_findings === 'number') m.withFindings = top.with_findings;
  if (typeof top.with_quality_findings === 'number') m.withQuality = top.with_quality_findings;

  for (const n of settings) {
    let s = m.settings.find((x) => x.id === n.id);
    if (!s) { s = { id: n.id, label: n.label, total: zero(), atRisk: zero(), approx: true }; m.settings.push(s); }
    const v = valsOf(n, r.measure);
    const risk = n.at_risk as Partial<Vals> | undefined;
    for (const k of list) {
      s.total[k] = num(v[k]);
      if (risk && typeof risk === 'object' && k in risk) { s.atRisk[k] = num(risk[k]); s.approx = false; }
    }
  }
  for (const id of STAGES) {
    const n = byId.get(id) ?? r.nodes.find((x) => x.stage === id);
    if (!n) continue;
    let st = m.stages.find((x) => x.id === id);
    if (!st) { st = { id, label: n.label, v: zero() }; m.stages.push(st); }
    const v = valsOf(n, r.measure);
    for (const k of list) st.v[k] = num(v[k]);
  }
  m.stages.sort((a, b) => STAGES.indexOf(a.id) - STAGES.indexOf(b.id));

  leakNodes.forEach((n) => {
    let L = m.leaks.find((x) => x.id === n.id);
    const links = into(n.id);
    if (!L) {
      const types = Array.isArray(n.types) ? (n.types as string[]) : LEAK_TYPES[n.id] ?? [n.id];
      L = {
        id: n.id, label: n.label || LEAK_LABEL[n.id] || n.id, from: links[0] ? stageOf(links[0].source, byId) : 'coded', types,
        description: typeof n.description === 'string' && n.description ? n.description : LEAK_TEXT[n.id] ?? '', dominant: 'neutral', side: 'below', parts: [],
        total: zero(), byHospital: { count: {}, dollars: {}, quality: {} }, encounters: [], more: null,
        query: types.some((t) => QUERY_TYPES.includes(t)), ifAnswered: null,
      };
      m.leaks.push(L);
    }
    const lk = L;
    // A query's gap is money owed if the provider confirms it: it runs with the owed money, whatever the link says.
    const dirOf = (x: unknown): Dir => { const d = asDir(x); return lk.query && d === 'neutral' ? 'up' : d; };
    const parts = links.length ? links : [{ source: 'coded', target: n.id, value: n.value, direction: dirOf(n.direction) } as RiverLink];
    const newPart = (dir: Dir): PartM => ({ leak: lk.id, dir, v: zero(), bySetting: { count: {}, dollars: {}, quality: {} } });
    for (const link of parts) {
      const dir = dirOf(link.direction);
      let p = lk.parts.find((x) => x.dir === dir);
      if (!p) { p = newPart(dir); lk.parts.push(p); }
      const v = valsOf(link as { value: number; values?: unknown }, r.measure);
      for (const k of list) p.v[k] = Math.abs(num(v[k]));
    }
    // A leak whose findings go both ways on one link (the server sends level and status as two links, the others as
    // one): its dollars split into what coding missed (node.up) and what was billed without support (node.down), so the
    // blue figures add up to the headline's missed dollars and the orange ones to its unsupported dollars, to the cent.
    if (list.includes('dollars') && typeof n.up === 'number' && typeof n.down === 'number') {
      for (const [dir, v] of [['up', Math.abs(n.up)], ['down', Math.abs(n.down)]] as [Dir, number][]) {
        let p = lk.parts.find((x) => x.dir === dir);
        if (!p && v > 0) { p = newPart(dir); lk.parts.push(p); }
        if (p) p.v.dollars = v;
      }
      for (const p of lk.parts) if (p.dir === 'neutral') p.v.dollars = 0;
    }
    for (const k of list) lk.total[k] = lk.parts.reduce((a, p) => a + p.v[k], 0);
    const bs = n.by_setting as Partial<Record<Measure, Record<string, number>>> | undefined;
    const bh = n.by_hospital as Partial<Record<Measure, Record<string, number>>> | undefined;
    for (const k of list) {
      if (bh?.[k]) lk.byHospital[k] = { ...bh[k] };
      // Each part's spread over settings: from its link when given, else the leak's spread in proportion.
      const spread = bs?.[k];
      for (const p of lk.parts) {
        const own = (parts.find((x) => dirOf(x.direction) === p.dir)?.by_setting as Partial<Record<Measure, Record<string, number>>> | undefined)?.[k];
        p.bySetting[k] = {};
        const share = lk.total[k] ? p.v[k] / lk.total[k] : 0;
        if (own) for (const [sid, v] of Object.entries(own)) p.bySetting[k][sid] = num(v);
        else if (spread) for (const [sid, v] of Object.entries(spread)) p.bySetting[k][sid] = num(v) * share;
      }
    }
    if (Array.isArray(n.encounters)) lk.encounters = (n.encounters as Record<string, unknown>[]).map((e) => encounterOf(e, lk.id, m.hospitals));
    if (n.more && typeof n.more === 'object') {
      const mo = n.more as Partial<Vals>;
      lk.more = { count: num(mo.count), dollars: num(mo.dollars), quality: num(mo.quality) };
    }
    const ia = n.if_answered as Record<string, unknown> | undefined;
    if (ia && typeof ia === 'object' && num(ia.amount) > 0) {
      lk.ifAnswered = {
        amount: num(ia.amount), queries: num(ia.queries), openQueries: num(ia.open_queries), note: String(ia.note ?? ''),
        bySetting: Object.fromEntries(Object.entries((ia.by_setting ?? {}) as Record<string, unknown>).map(([k, v]) => [k, num(v)])),
        receipts: (Array.isArray(ia.receipts) ? ia.receipts as Record<string, unknown>[] : [])
          .map((x) => ({ id: String(x.id ?? ''), amount: num(x.amount), queries: num(x.queries) })),
      };
    }
    // A leak that goes both ways ('both', or no direction) takes the direction of its larger part in dollars; a query's
    // leak runs with the owed money.
    const said = n.direction === 'up' || n.direction === 'down' || n.direction === 'neutral' ? dirOf(n.direction) : null;
    const dom = [...lk.parts].filter((p) => p.dir !== 'neutral')
      .sort((a, b) => Math.abs(b.v.dollars) - Math.abs(a.v.dollars) || b.v.count - a.v.count)[0] ?? lk.parts[0];
    lk.dominant = lk.query ? 'up' : said ?? dom?.dir ?? 'neutral';
    lk.side = lk.dominant === 'up' ? 'above' : 'below';
  });
  // Leaks above the river in stage order (the earliest outermost); below, down before neutral, then stage order.
  const order = new Map(m.leaks.map((l, i) => [l.id, i]));
  m.leaks.sort((a, b) => (a.side === b.side ? 0 : a.side === 'above' ? -1 : 1)
    || (a.side === 'below' ? (a.dominant === 'neutral' ? 1 : 0) - (b.dominant === 'neutral' ? 1 : 0) : 0)
    || STAGES.indexOf(a.from) - STAGES.indexOf(b.from) || order.get(a.id)! - order.get(b.id)!);

  for (const k of list) {
    m.measures.add(k);
    const block = (r.measures as Partial<Record<Measure, { headline?: { parts?: HeadlinePart[] }; receipts?: Receipt[] }>> | undefined)?.[k];
    m.headline[k] = block?.headline?.parts ?? (k === r.measure ? r.headline?.parts : m.headline[k]);
    m.receipts[k] = block?.receipts ?? (k === r.measure ? r.receipts : m.receipts[k]);
    const u = (r.units as Partial<Record<Measure, string>> | undefined)?.[k];
    if (u) m.units[k] = u;
    fillAtRisk(m, k);
  }
  return m;
}

function idx(list: string[], id: string): number { const i = list.indexOf(id); return i < 0 ? 99 : i; }

/** A setting's gap: from the leaks' spread when the payload gives it, else in proportion to the setting's size. */
function fillAtRisk(m: RiverModel, k: Measure): void {
  const gap = m.leaks.reduce((a, l) => a + l.total[k], 0);
  const known = m.leaks.every((l) => l.parts.every((p) => Object.keys(p.bySetting[k]).length > 0));
  if (known) {
    for (const s of m.settings) {
      const v = m.leaks.reduce((a, l) => a + l.parts.reduce((b, p) => b + (p.bySetting[k][s.id] ?? 0), 0), 0);
      if (s.approx || !s.atRisk[k]) s.atRisk[k] = v;
    }
    return;
  }
  const total = m.settings.reduce((a, s) => a + s.total[k], 0) || 1;
  for (const s of m.settings) if (s.approx || !s.atRisk[k]) s.atRisk[k] = (gap * s.total[k]) / total;
  for (const l of m.leaks) for (const p of l.parts) for (const s of m.settings) p.bySetting[k][s.id] = (p.v[k] * s.atRisk[k]) / (gap || 1);
}

function encounterOf(e: Record<string, unknown>, leak: string, hospitals: Map<string, string>): EncounterM {
  const v = (e.values ?? {}) as Partial<Vals>;
  const hid = String(e.hospital_id ?? '');
  const dir = asDir(e.direction);
  // Dollars are signed: a payload that sends magnitudes with a direction gets its down amounts negated.
  const dollars = num(v.dollars ?? e.dollars_delta);
  return {
    csn: String(e.csn ?? ''), caseId: (e.case_id as string | null) ?? null, reference: !!(e.reference ?? e.chart_level ?? e.case_id), leak, dir,
    setting: String(e.setting ?? ''), hospitalId: hid, hospital: String(e.hospital ?? hospitals.get(hid) ?? hid), payerId: String(e.payer_id ?? ''),
    discharge: String(e.discharge ?? e.discharge_ts ?? ''), summary: String(e.summary ?? ''), change: (e.change as string | null) ?? null,
    v: { count: num(v.count ?? 1), dollars: dir === 'down' ? -Math.abs(dollars) : dollars, quality: num(v.quality) },
    atRisk: typeof e.dollars_at_risk === 'number' ? e.dollars_at_risk : null,
    defense: defenseOf(e.defense),
    attribution: (Array.isArray(e.attribution) ? e.attribution as Record<string, unknown>[] : [])
      .filter((a) => num(a.dollars) > 0).map((a) => ({ code: String(a.code ?? ''), dollars: num(a.dollars), effect: String(a.effect ?? '') })),
  };
}

function defenseOf(x: unknown): DefenseM | null {
  if (!x || typeof x !== 'object') return null;
  const d = x as Record<string, { drg?: string; price?: number } | number | string | undefined>;
  const pick = (k: string) => { const o = d[k] as { drg?: string; price?: number } | undefined; return o && typeof o === 'object' ? { drg: String(o.drg ?? ''), price: num(o.price) } : null; };
  const billed = pick('billed'), denied = pick('if_denied');
  if (!billed || !denied) return null;
  return { atRisk: num(d.at_risk), billed, ifDenied: denied, ifDeniedWithCodes: pick('if_denied_with_codes'), policy: String(d.policy ?? '') };
}

function parseAsOf(x: unknown, hospitals: Map<string, string>): AsOfM | null {
  if (!x || typeof x !== 'object') return null;
  const o = x as Record<string, unknown>;
  // The fixture's `rule` block; the server's flat `versions` ({ reproduce, reprice, deployed_on }); or its current shape,
  // `versions: { from: { msdrg_weights }, to: { msdrg_weights } }` with `window: { from, to, deployed_on }`.
  const v = (o.versions ?? {}) as Record<string, unknown>;
  const side = (k: 'from' | 'to') => (v[k] && typeof v[k] === 'object' ? (v[k] as Record<string, string>).msdrg_weights : undefined);
  const flat = Object.fromEntries(Object.entries(v).filter(([, x]) => typeof x === 'string')) as Record<string, string>;
  const win = (o.window && typeof o.window === 'object' ? o.window : {}) as Record<string, string>;
  const rule = { ...flat, ...((o.rule ?? {}) as Record<string, string>) };
  const claims = Array.isArray(o.claims) ? (o.claims as Record<string, unknown>[]) : [];
  return {
    label: String(o.label ?? 'Priced on superseded weights'),
    summary: String(o.summary ?? ''),
    note: String(o.note ?? ''),
    rule: {
      family: rule.family ?? 'msdrg_weights', reproduce: rule.reproduce ?? side('from') ?? '', reprice: rule.reprice ?? side('to') ?? '',
      publishedFr: rule.published_fr ?? '', publishedCn: rule.published_cn ?? '', effective: rule.effective ?? '',
      deployedCn: rule.deployed_cn ?? rule.deployed_on ?? win.deployed_on ?? '',
    },
    claims: claims.map((c) => ({
      csn: String(c.csn ?? c.id), hospitalId: String(c.hospital_id ?? ''), hospital: String(c.hospital ?? hospitals.get(String(c.hospital_id)) ?? ''),
      payerId: String(c.payer_id ?? ''), drg: String(c.drg ?? ''), title: String(c.title ?? ''), discharge: String(c.discharge ?? ''),
      pricedOn: String(c.priced_on ?? c.discharge ?? '').slice(0, 10), reproduce: num(c.reproduce), reprice: num(c.reprice),
      delta: typeof c.amount === 'number' ? c.amount : typeof c.delta === 'number' ? c.delta : Math.round((num(c.reprice) - num(c.reproduce)) * 100) / 100,
      wFr: num(c.weight_reproduce), wCn: num(c.weight_reprice),
    })),
  };
}

/** Dates the server's as-of block leaves out, from the weight table versions: publication, effect and local deployment. */
export function fillAsOfDates(a: AsOfM, versions: Version[]): void {
  const find = (id: string) => versions.find((v) => v.label === id || v.version_id === id);
  const fr = find(a.rule.reproduce), cn = find(a.rule.reprice);
  const local = (cn?.local ?? null) as { deployed_on?: string | null } | null;
  a.rule.publishedFr ||= fr?.published_on ?? '';
  a.rule.effective ||= fr?.valid_from ?? cn?.valid_from ?? '';
  a.rule.publishedCn ||= cn?.published_on ?? '';
  a.rule.deployedCn ||= cn?.deployed_on ?? local?.deployed_on ?? '';
}

// Questions the views ask -----------------------------------------------------------------------------------------------

export const gapOf = (m: RiverModel, k: Measure): number => m.leaks.reduce((a, l) => a + l.total[k], 0);
export const leakById = (m: RiverModel, id: string | null): LeakM | undefined => (id ? m.leaks.find((l) => l.id === id) : undefined);
export const settingLabel = (m: RiverModel, id: string): string => m.settings.find((s) => s.id === id)?.label ?? id.replace(/_/g, ' ');
/** A leak's value in one direction (up: what coding missed; down: what was billed without support). */
export const partOf = (l: LeakM, d: Dir, k: Measure): number => l.parts.find((p) => p.dir === d)?.v[k] ?? 0;
/** A leak with value both ways in a measure: its band splits and its card shows both figures. */
export const mixedIn = (l: LeakM, k: Measure): boolean => partOf(l, 'up', k) > 0 && partOf(l, 'down', k) > 0;
/** A leak with nothing in a measure (and, in dollars, no conditional value): one footer line holds all of them. */
export const quietIn = (l: LeakM, k: Measure): boolean => l.total[k] <= 0 && !(k === 'dollars' && l.ifAnswered);
/** A leak's share of the gap, in words: "18%", "<1%" for a sliver, "0%" only for nothing. */
export function shareText(v: number, gap: number): string {
  if (!(v > 0) || !(gap > 0)) return '0%';
  const p = (v / gap) * 100;
  return p < 0.5 ? '<1%' : `${Math.round(p)}%`;
}

/** The leak with the largest value in a measure. */
export function biggestLeak(m: RiverModel, k: Measure): LeakM | undefined {
  return [...m.leaks].sort((a, b) => b.total[k] - a.total[k])[0];
}

/** The claims affected by the weight correction as of a moment: priced by then and before the corrected weights went live. */
export function asOfState(a: AsOfM, t: number): {
  phase: 'before' | 'published' | 'corrected' | 'pricing' | 'deployed'; claims: AsOfClaim[]; reproduce: number; reprice: number;
} {
  const ms = (d: string) => new Date(`${d}T00:00:00`).getTime();
  const d = new Date(t);
  const day = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const claims = a.claims.filter((c) => c.pricedOn <= day);
  const reproduce = sum(claims.map((c) => c.reproduce));
  const reprice = sum(claims.map((c) => c.reprice));
  let phase: 'before' | 'published' | 'corrected' | 'pricing' | 'deployed' = 'before';
  if (a.rule.publishedFr && t >= ms(a.rule.publishedFr)) phase = 'published';
  if (a.rule.publishedCn && t >= ms(a.rule.publishedCn)) phase = 'corrected';
  if (a.rule.effective && t >= ms(a.rule.effective)) phase = 'pricing';
  if (a.rule.deployedCn && t >= ms(a.rule.deployedCn)) phase = 'deployed';
  return { phase, claims, reproduce, reprice };
}

/** Add amounts in cents, so totals land exactly on the receipts. */
export function sum(xs: number[]): number {
  return Math.round(xs.reduce((a, x) => a + Math.round(x * 100), 0)) / 100;
}

/** A headline part's receipts as rows with amounts: SPEC 5.2 objects as they are, ids looked up in the payload's list. */
/** A headline number's receipts with their amounts (or counts) and labels, from the payload's pool or a name for the id. */
export function receiptRows(receipts: (string | ReceiptRef)[] | undefined, pool: Receipt[] | undefined, name?: (id: string) => string | undefined): ReceiptRef[] {
  return (receipts ?? []).map((r) => {
    const ref: ReceiptRef = typeof r === 'string' ? { id: r } : r;
    const hit = pool?.find((x) => x.id === ref.id);
    const amount = typeof ref.amount === 'number' ? ref.amount : typeof ref.count === 'number' ? ref.count : hit?.amount;
    return { ...ref, amount, label: (ref.label as string | undefined) ?? (hit?.label as string | undefined) ?? name?.(ref.id) ?? ref.id };
  });
}
