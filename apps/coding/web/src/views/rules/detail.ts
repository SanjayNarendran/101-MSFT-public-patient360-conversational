// The right panel for the rules view: a version with both clocks (and, for the FY2027 weights, what the correction changed
// and the claims priced on the August table), a rule with its citation, body, diff, tests and approvals, and the links
// that reproduce or reprice an encounter under the chosen clocks (#/encounter/{csn}?mode=&as_of=&version=).

import { append, button, fmtDate, fmtNum, h, s, sourceTag, tag, wallNow, type Child } from '../../kit';
import type { Rule, RuleVersion } from '../../api';
import { approvedOn, DAY, dateOf, deployedOn, LANES, type Bar, type Clocks, type Correction, type Registry } from './model';
import { MODULE_LABEL, plain } from '../changes/model';
import type { Weights } from './history';

export const CASES: Record<string, { csn: string; label: string; date: string }> = {
  'c1-medicine': { csn: '9100000001', label: 'Sepsis with pneumonia, Pinecrest, discharged 27 Nov 2026', date: '2026-11-27' },
  'c2-emergency': { csn: '9100000002', label: 'Emergency visit to observation, Lakeshore, 3 Dec 2026', date: '2026-12-03' },
  'c3-surgery': { csn: '9100000003', label: 'Knee arthroscopy, Oakfield, 12 Nov 2026', date: '2026-11-12' },
  'c4-clinic': { csn: '9100000004', label: 'Clinic visit, Pinecrest, 14 Dec 2026', date: '2026-12-14' },
  'c5-births': { csn: '9100000005', label: 'Cesarean delivery, Lakeshore, discharged 12 Dec 2026', date: '2026-12-12' },
};

const sec = (title: string, meta: Child, ...body: Child[]) =>
  h('section', { class: 'cw-sec' }, h('div', { class: 'cw-sec-h' }, h('span', null, title), meta ? h('span', { class: 'meta' }, meta) : null), ...body);

const fd = (x: string | null | undefined) => (x ? fmtDate(x.slice(0, 10)) : '—');
/** The last day of a validity window: the registry's valid_to is exclusive (the next version's first day). */
const lastDay = (x: string | null | undefined) => {
  if (!x) return '—';
  const t = dateOf(x);
  return t == null ? '—' : fmtDate(t - DAY);
};

/** Plain names for the registry's keys and enumerations. */
const NAMES: Record<string, string> = {
  icd10cm: 'ICD-10-CM', icd10pcs: 'ICD-10-PCS', cpt: 'CPT', hcpcs: 'HCPCS', msdrg: 'MS-DRG grouper', msdrg_weights: 'MS-DRG weights, Table 5',
  ccmcc: 'CC and MCC lists', mce: 'Medicare code editor', pricing_ipps: 'IPPS rates', pricing_pfs: 'Physician fee schedule',
  pricing_nc_medicaid_base: 'NC Medicaid base rates', pricing_nc_medicaid_weights: 'NC Medicaid DRG weights', hcc: 'CMS-HCC', elixhauser: 'Elixhauser',
  smm: 'Severe maternal morbidity', obstetric_inpatient: 'obstetric inpatient', ed: 'emergency', em: 'E/M', poa: 'Present on admission',
};
/** Words for the abbreviations inside the registry's keys. */
const KEY_WORDS: Record<string, string> = {
  sbp: 'systolic blood pressure', dbp: 'diastolic blood pressure', uln: 'upper limit of normal', ldh: 'LDH', hr: 'heart rate',
  mvu: 'Montevideo units', ckd: 'CKD', hhs: 'HHS', poa: 'POA', ml: 'mL', hipaa: 'HIPAA', url: 'link', u: 'U', g: 'G',
  a1gdm: 'A1GDM', a2gdm: 'A2GDM', drg: 'DRG', cc: 'CC', mcc: 'MCC', em: 'E/M', ncci: 'NCCI', mce: 'MCE', cpt: 'CPT',
};
/** A key in words: a known name, else its parts as separate words ("billed_over" reads "billed over", "sbp_at_least"
 *  "systolic blood pressure at least", "codes_through_2026_08_31" "codes through 31 Aug 2026", "no_z794" "no Z79.4"). */
export const keyWords = (k: string): string => NAMES[k] ?? k
  .replace(/(\d{4})_(\d{2})_(\d{2})/g, (_m, y: string, mo: string, d: string) => fmtDate(`${y}-${mo}-${d}`))
  .split('_')
  .map((w) => KEY_WORDS[w] ?? (/^[a-z]\d{2}$/.test(w) || /^[a-z]\d{4}$/.test(w) ? w.toUpperCase()
    : /^[a-z]\d{3}$/.test(w) ? `${w.slice(0, 3).toUpperCase()}.${w.slice(3)}` : w))
  .join(' ');

/** Any value of a rule's body as words: lists joined, objects as "key: value" pairs, dates as dates, snake_case enums as
 *  words, never JSON. Long lists end with how many more there are. */
export function prose(v: unknown, depth = 0): string {
  if (v == null) return '—';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') return v.toLocaleString('en-US');
  if (typeof v === 'string') return /^\d{4}-\d{2}-\d{2}$/.test(v) ? fmtDate(v) : NAMES[v] ?? (/^[a-z][a-z0-9]*(_[a-z0-9]+)+$/.test(v) ? v.replace(/_/g, ' ') : v);
  if (Array.isArray(v)) {
    const head = v.slice(0, 12).map((x) => prose(x, depth + 1)).join(', ');
    return v.length > 12 ? `${head} and ${v.length - 12} more` : head;
  }
  const entries = Object.entries(v as Record<string, unknown>).filter(([, x]) => x != null);
  const text = entries.map(([k, x]) => `${keyWords(k)}: ${prose(x, depth + 1)}`).join('; ');
  return depth > 0 ? `(${text})` : text;
}

/** A diff's path in words: "criteria.isolated_fever" reads "criteria › isolated fever", "terms[3]" "terms › 4". */
const pathWords = (p: string): string => p.replace(/\[(\d+)\]/g, (_m, n: string) => `.${Number(n) + 1}`).split('.').map(keyWords).join(' › ');

/** A rule's kind and module in words. */
const RULE_KIND: Record<string, string> = {
  setting: 'Setting rule', coding: 'Coding rule', pricing: 'Pricing rule', quality: 'Quality rule', signal: 'Clinical signal',
  edit: 'Claim edit', payer_policy: 'Payer policy', query_template: 'Query template', guideline: 'Guideline rule',
};
const moduleName = (m: string) => (m === 'all' ? 'every module' : MODULE_LABEL[m] ?? human(m));
/** What a rule is, in words: the official guidelines' rules by their source, the rest by their kind. */
const ruleKind = (r: Rule): string => (/^GL-/.test(r.rule_id) ? 'Guideline rule' : RULE_KIND[r.kind] ?? human(r.kind));

/** A citation's short form: the document's name, or the site it lives on when the citation is a bare link. */
export function citeShort(citation: string | null | undefined): string {
  const c = (citation ?? '').trim();
  if (/^https?:\/\//.test(c)) return `Source page on ${host(c.split(/\s/)[0]) || 'the publisher\'s site'}`;
  return c.split(',')[0]?.replace(/\s*https?:\/\/\S+/g, '').trim() ?? '';
}

/** A test's name from its id: "c2-what-if-inpatient" reads "What if inpatient", "o80-twins" "O80 twins". */
export function testName(id: string): string {
  const t = id.replace(/^c\d+-/, '').replace(/\byes-no\b/, 'yes/no').split('-')
    .map((w) => (/^[a-z]\d{2}(\.\d+)?$/.test(w) ? w.toUpperCase() : w)).join(' ');
  return t[0]!.toUpperCase() + t.slice(1);
}

/** "c2-emergency" reads "Case 2 · Emergency". */
export function caseName(ref: string): string {
  const m = /^c(\d+)-(.+)$/.exec(ref);
  return m ? `Case ${m[1]} · ${m[2]![0]!.toUpperCase()}${m[2]!.slice(1).replace(/-/g, ' ')}` : ref;
}

/** A registry key or enumeration in words: a known name, else snake_case as a sentence ("code_as_established" → "Code as
 *  established"). Codes and anything else with capitals or dots stay as they are. */
export function human(v: string): string {
  if (NAMES[v]) return NAMES[v]!;
  if (!/^[a-z][a-z0-9]*(_[a-z0-9]+)+$/.test(v)) return v;
  const t = v.replace(/_/g, ' ');
  return t[0]!.toUpperCase() + t.slice(1);
}
const host = (u?: string | null) => { try { return u ? new URL(u).hostname.replace(/^www\./, '') : ''; } catch { return ''; } };

export interface PanelParts { eyebrow: Child; title: Child; sub: Child; tags: HTMLElement[]; body: Child; foot: Child; width?: string }

/** The two clocks of one version as a small drawing: valid time on the bar, the record under it, the marks on the record. */
export function clocksFigure(c: Clocks, from: number | null, to: number | null): SVGSVGElement {
  const W = 520;
  const pts = [from, to, dateOf(c.published_on), dateOf(c.recorded_at), dateOf(c.superseded_at), dateOf(approvedOn(c)), dateOf(deployedOn(c))].filter((x): x is number => x != null);
  const lo = Math.min(...pts) - 20 * DAY, hi = Math.max(...pts, (from ?? 0) + 60 * DAY) + 20 * DAY;
  const X = (t: number) => 8 + ((t - lo) / (hi - lo)) * (W - 16);
  const svg = s('svg', { class: 'rh-clocks', viewBox: `0 0 ${W} 74`, 'aria-label': 'Valid time and recorded time' });
  if (from != null) {
    const xb = to != null ? X(to) : W - 8;
    svg.append(s('rect', { x: X(from), y: 10, width: Math.max(2, xb - X(from)), height: 14, rx: 1.5, style: c.superseded_at ? 'fill: url(#ccc-hatch-ink); stroke: var(--text-2)' : 'fill: var(--text-2)' }));
    svg.append(s('text', { x: X(from) + 4, y: 21, class: 'rh-cl-t', style: `fill: ${c.superseded_at ? 'var(--text)' : 'var(--bg)'}` }, 'valid'));
  }
  const rec = dateOf(c.recorded_at), sup = dateOf(c.superseded_at);
  if (rec != null) {
    svg.append(s('line', { x1: X(rec), x2: sup != null ? X(sup) : W - 8, y1: 36, y2: 36, style: 'stroke: var(--text-2); stroke-width: 2' }));
    if (sup != null) svg.append(s('line', { x1: X(sup), x2: X(sup), y1: 31, y2: 41, style: 'stroke: var(--text-2); stroke-width: 2' }));
  }
  const dep = dateOf(deployedOn(c));
  if (dep != null && from != null && dep > from) {
    svg.append(s('rect', { x: X(from), y: 10, width: X(dep) - X(from), height: 14, style: 'fill: url(#ccc-hatch-accent); stroke: var(--accent)' }));
  }
  // The marks as the history draws them: a tick (published), a small square (recorded), an end tick (superseded), a
  // hollow square (approved) and a blue square (deployed here).
  const marks: [string, number | null, 'tick' | 'rec' | 'end' | 'hollow' | 'dep'][] = [
    ['published', dateOf(c.published_on), 'tick'], ['recorded', rec, 'rec'], ['superseded', sup, 'end'],
    ['approved', dateOf(approvedOn(c)), 'hollow'], ['deployed here', dep, 'dep'],
  ];
  let lastX = -99, lane = 0, maxLane = 0;
  for (const [k, t, shape] of marks) {
    if (t == null) continue;
    const x = X(t);
    lane = Math.abs(x - lastX) < 70 ? lane + 1 : 0;
    maxLane = Math.max(maxLane, lane);
    lastX = x;
    if (shape === 'tick') svg.append(s('rect', { x: x - 1, y: 31, width: 2, height: 10, style: 'fill: var(--text)' }));
    else if (shape === 'rec') svg.append(s('rect', { x: x - 2.5, y: 33.5, width: 5, height: 5, style: 'fill: var(--text-2)' }));
    else if (shape === 'hollow') svg.append(s('rect', { x: x - 3.5, y: 32.5, width: 7, height: 7, style: 'fill: var(--panel); stroke: var(--text); stroke-width: 1.2' }));
    else if (shape === 'dep') svg.append(s('rect', { x: x - 3.5, y: 32.5, width: 7, height: 7, style: 'fill: var(--blue)' }));
    svg.append(s('text', { x: Math.min(x, W - 96), y: 56 + lane * 13, class: 'rh-cl-l' }, `${k} ${fmtDate(t).replace(/ 20(\d\d)$/, " '$1")}`));
  }
  svg.setAttribute('viewBox', `0 0 ${W} ${62 + maxLane * 13}`);
  return svg;
}

function clocksTable(c: Clocks, from: number | null, to: number | null): HTMLElement {
  const row = (k: string, v: Child, cls = '') => [h('dt', null, k), h('dd', { class: cls }, v)];
  return h('dl', { class: 'rh-dl' },
    row('Valid', from != null ? `${fmtDate(from)} to ${to != null ? fmtDate(to - DAY) : 'no end date'}` : '—'),
    row('Published', fd(c.published_on)),
    row('Recorded', fd(c.recorded_at)),
    row('Superseded', c.superseded_at ? `${fd(c.superseded_at)}${c.superseded_by?.length ? ` by ${c.superseded_by.join(', ')}` : ''}` : 'no', c.superseded_at ? 't-accent' : ''),
    row('Approved here', approvedOn(c) ? `${fd(approvedOn(c))}${c.local?.approved_by ? `, ${c.local.approved_by}` : ''}` : 'not tracked'),
    row('Deployed here', deployedOn(c) ? `${fd(deployedOn(c))}${c.local?.notes ? '' : ''}` : 'not tracked', deployedOn(c) ? 't-blue' : ''));
}

/** Reproduce (what was decided then) and reprice (what it comes to under a version) for one encounter. */
export function encounterLinks(opts: { encounters: { csn: string; label: string; asOf: string }[]; version?: string; note?: string }): HTMLElement {
  const wrap = h('div', { class: 'rh-enc' });
  const sel = h('select', { class: 'rh-sel', 'aria-label': 'Encounter' }, opts.encounters.map((e) => h('option', { value: e.csn }, `${e.csn} · ${e.label}`)));
  const asOf = h('input', { type: 'date', class: 'rh-date', value: opts.encounters[0]?.asOf ?? '', 'aria-label': 'As of' });
  const repro = h('a', { class: 'btn primary rh-go', 'data-mode': 'reproduce' }, 'Reproduce as of that day');
  const repr = h('a', { class: 'btn rh-go', 'data-mode': 'reprice' }, opts.version ? `Reprice under ${opts.version}` : 'Reprice under today\'s versions');
  const update = () => {
    const csn = sel.value;
    const e = opts.encounters.find((x) => x.csn === csn);
    if (e && document.activeElement !== asOf) asOf.value = e.asOf;
    repro.setAttribute('href', `#/encounter/${encodeURIComponent(csn)}?mode=reproduce&as_of=${asOf.value}`);
    repr.setAttribute('href', `#/encounter/${encodeURIComponent(csn)}?mode=reprice${opts.version ? `&version=${encodeURIComponent(opts.version)}` : ''}`);
  };
  sel.addEventListener('change', () => { asOf.value = opts.encounters.find((x) => x.csn === sel.value)?.asOf ?? asOf.value; update(); });
  asOf.addEventListener('input', update);
  update();
  append(wrap,
    h('div', { class: 'rh-enc-row' }, h('label', null, h('span', { class: 'eyebrow' }, 'Encounter'), sel), h('label', null, h('span', { class: 'eyebrow' }, 'As of'), asOf)),
    h('div', { class: 'cw-row' }, repro, repr),
    opts.note ? h('p', { class: 'faint' }, opts.note) : null);
  return wrap;
}

// The FY2027 weights ---------------------------------------------------------------------------------------------------------

/** Every DRG's change from the final rule to the correction, sorted, so the size of the correction shows. */
function weightsFigure(W: Weights): HTMLElement {
  const rows = W.drgs.map(([drg, , , fr, cn]) => ({ drg, d: fr ? ((cn - fr) / fr) * 100 : 0 })).sort((a, b) => a.d - b.d);
  const Wd = 520, Hh = 120, mid = 62;
  const max = Math.max(...rows.map((r) => Math.abs(r.d)), 0.01);
  const x = (i: number) => 6 + (i / (rows.length - 1)) * (Wd - 12);
  const y = (d: number) => mid - (d / max) * 50;
  let up = '', down = '';
  rows.forEach((r, i) => {
    if (!r.d) return;
    const seg = `M${x(i).toFixed(1)},${mid}V${y(r.d).toFixed(1)}`;
    if (r.d > 0) up += seg; else down += seg;
  });
  const svg = s('svg', { class: 'rh-wfig', viewBox: `0 0 ${Wd} ${Hh}`, 'aria-label': 'Weight changes from the final rule to the correction, every DRG' },
    s('line', { x1: 6, x2: Wd - 6, y1: mid, y2: mid, style: 'stroke: var(--border-strong)' }),
    s('path', { d: down, style: 'stroke: var(--accent); stroke-width: .9' }),
    s('path', { d: up, style: 'stroke: var(--blue); stroke-width: .9' }));
  const i807 = rows.findIndex((r) => r.drg === '807');
  if (i807 >= 0) {
    const r = rows[i807]!;
    svg.append(s('line', { x1: x(i807), x2: x(i807), y1: y(r.d) - 4, y2: 14, style: 'stroke: var(--text); stroke-width: 1' }),
      s('rect', { x: x(i807) - 2.5, y: y(r.d) - 2.5, width: 5, height: 5, style: 'fill: var(--text)' }),
      s('text', { x: x(i807) - 4, y: 10, class: 'rh-wl', 'text-anchor': 'end' }, 'DRG 807 · 0.6802 → 0.6805'));
  }
  const lo = rows[0]!, hi = rows[rows.length - 1]!;
  svg.append(s('text', { x: 8, y: Hh - 4, class: 'rh-wl', style: 'fill: var(--accent)' }, `DRG ${lo.drg} ${lo.d.toFixed(2)}%`),
    s('text', { x: Wd - 8, y: Hh - 4, class: 'rh-wl', 'text-anchor': 'end', style: 'fill: var(--blue)' }, `DRG ${hi.drg} +${hi.d.toFixed(2)}%`));
  return h('figure', { class: 'rh-wbox' }, svg,
    h('figcaption', null, `${W.counts.changed} of ${W.counts.drgs} weights moved, ${W.counts.up} up and ${W.counts.down} down; the largest move is ${Math.max(Math.abs(lo.d), hi.d).toFixed(2)}%. Each line is one DRG, sorted by its change.`));
}

function movers(W: Weights): HTMLElement {
  const rows = W.drgs.map(([drg, mdc, , fr, cn]) => ({ drg, mdc, fr, cn, d: fr ? ((cn - fr) / fr) * 100 : 0 }));
  const pick = [...rows.sort((a, b) => a.d - b.d).slice(0, 3), ...rows.filter((r) => ['807', '805', '871'].includes(r.drg)), ...rows.slice(-3)];
  const seen = new Set<string>();
  const list = pick.filter((r) => (seen.has(r.drg) ? false : (seen.add(r.drg), true)));
  return h('table', { class: 'tbl dense rh-mv' },
    h('thead', null, h('tr', null, h('th', null, 'DRG'), h('th', null, 'Title'), h('th', { class: 'r' }, 'Final rule'), h('th', { class: 'r' }, 'Correction'), h('th', { class: 'r' }, 'Change'))),
    h('tbody', null, list.map((r) => h('tr', { class: r.drg === '807' ? 'on' : '' },
      h('td', { class: 'mono' }, r.drg), h('td', { class: 'rh-mv-t' }, W.titles[r.drg] ?? ''),
      h('td', { class: 'r mono' }, r.fr.toFixed(4)), h('td', { class: 'r mono' }, r.cn.toFixed(4)),
      h('td', { class: `r mono ${r.d > 0 ? 't-blue' : r.d < 0 ? 't-accent' : ''}` }, `${r.d > 0 ? '+' : ''}${r.d.toFixed(3)}%`)))));
}

/** 1 to 8 Oct 2026, or 28 Sep 2026 to 8 Oct 2026. */
export function dayRange(a: string, b: string): string {
  return a.slice(0, 7) === b.slice(0, 7) ? `${Number(a.slice(8, 10))} to ${fmtDate(b)}` : `${fmtDate(a)} to ${fmtDate(b)}`;
}

const usd = (x: number) => `$${Math.round(x).toLocaleString('en-US')}`;
export const signedUsd = (x: number): string => `${x < 0 ? '−' : '+'}$${Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** The accounts priced on the August table, as the app server counts them (ccc.reconcile.impact.fy2027_correction). */
function claimsBlock(corr: Correction | null): HTMLElement {
  if (!corr || !corr.available) {
    return h('p', { class: 'faint' }, corr?.message ? plain(corr.message) : 'Asking the app server for the correction\'s accounts.');
  }
  const rows = corr.hospitals;
  return h('div', null,
    h('div', { class: 'rh-fig3' },
      h('div', null, h('span', { class: 'l' }, 'Accounts'), h('b', { class: 't-accent' }, fmtNum(corr.count))),
      corr.totals ? h('div', null, h('span', { class: 'l' }, 'On the August table'), h('b', null, usd(corr.totals.reproduce))) : null,
      corr.totals ? h('div', null, h('span', { class: 'l' }, 'Repriced on the correction'), h('b', { class: 't-blue' }, usd(corr.totals.reprice))) : null),
    h('p', { class: 'rh-net' }, h('span', { class: 'l' }, 'Net move'), h('b', { class: 'mono' }, signedUsd(corr.amount)), h('span', { class: 'faint' }, ' · once per account · Simulated')),
    h('p', null, `Repricing moves ${signedUsd(corr.amount)} in all, once per account. Small money; the record still has to say which table priced each account, and reproduction does.`),
    rows.length ? h('table', { class: 'tbl dense rh-hosp' },
      h('thead', null, h('tr', null, h('th', null, 'Hospital'), h('th', { class: 'r' }, 'Accounts'), h('th', { class: 'r' }, 'August table'), h('th', { class: 'r' }, 'Correction'), h('th', { class: 'r' }, 'Difference'))),
      h('tbody', null, rows.slice(0, 6).map((x) => h('tr', null,
        h('td', null, x.name), h('td', { class: 'r' }, fmtNum(x.count)), h('td', { class: 'r' }, usd(x.reproduce)),
        h('td', { class: 'r' }, usd(x.reprice)), h('td', { class: 'r' }, signedUsd(x.delta)))))) : null,
    rows.length > 6 ? h('p', { class: 'faint' }, `${rows.length - 6} more hospitals, ${fmtNum(rows.slice(6).reduce((a, x) => a + x.count, 0))} accounts.`) : null,
    corr.eligibility ? h('p', { class: 'faint' }, plain(corr.eligibility)) : null,
    h('p', { class: 'faint' }, corr.live ? 'From the app server\'s count of the correction · Simulated accounts' : 'Snapshot of the app server\'s count of the correction · Simulated accounts'));
}

/** The accounts the correction moves most, to reproduce as of their pricing day or reprice under the correction. */
export function correctionEncounters(corr: Correction | null): { csn: string; label: string; asOf: string }[] {
  if (!corr) return [];
  return corr.accounts.filter((a) => a.csn).sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta)).slice(0, 10)
    .map((a) => ({ csn: a.csn!, label: `${corr.names[a.hospital] ?? a.hospital}, DRG ${a.drg}, discharged ${fmtDate(a.discharge)}, ${signedUsd(a.delta)}`, asOf: a.priced_on ?? a.discharge }));
}

// Panels ----------------------------------------------------------------------------------------------------------------------

export function versionPanel(b: Bar, W: Weights, extra: { impact?: Record<string, unknown> | null; corr?: Correction | null; encounters: { csn: string; label: string; asOf: string }[]; encNote?: string; onChanges?: () => void }): PanelParts {
  const c = b.clocks!;
  const lane = LANES.find((l) => l.id === b.lane);
  const weights = c.version_id === 'CMS-1849-CN' || c.version_id === 'CMS-1849-FR';
  const state = c.superseded_at ? 'Superseded' : b.from != null && b.from > wallNow().getTime() ? 'Applies later' : b.to != null && b.to <= wallNow().getTime() ? 'Past' : 'In force';
  const tags: HTMLElement[] = [sourceTag(host(c.source_url) || 'Registry', c.published_on ?? c.recorded_at ?? null)];
  tags.push(state === 'Superseded' ? tag('fill', 'Superseded') : tag('plain', state));
  if (deployedOn(c)) tags.push(tag('sim', `Deployed here ${fd(deployedOn(c))} · Simulated`));
  const body: Child[] = [
    sec('Two clocks', 'valid · recorded', clocksFigure(c, b.from, b.to), clocksTable(c, b.from, b.to)),
  ];
  if (weights) {
    body.push(sec('What the correction changed', 'Table 5 · CMS-1849-FR to CN', weightsFigure(W), movers(W)));
    const w = extra.corr?.window;
    body.push(sec(w ? `Accounts priced ${dayRange(w.from, w.to)}` : 'Accounts priced on the August table', tag('sim'), claimsBlock(extra.corr ?? null)));
  }
  const im = extra.impact;
  if (im && im.available) {
    body.push(sec('What it changes here', `${fmtNum(Number(im.count ?? 0))} encounters`, h('p', null, plain(String(im.summary ?? im.message ?? '')))));
  } else if (!weights) {
    body.push(sec('What it changes here', '', h('p', { class: 'faint' }, im?.message ? plain(String(im.message)) : 'Counts appear once the engines have built the encounters.')));
  }
  body.push(sec('Reproduce or reprice', 'one encounter', encounterLinks({ encounters: extra.encounters, version: c.version_id, note: extra.encNote })));
  if (c.notes || c.source_sha256) {
    body.push(sec('Source', host(c.source_url), h('p', null, plain(c.notes)), c.source_sha256 ? h('p', { class: 'mono faint rh-sha' }, `SHA-256 ${c.source_sha256.slice(0, 16)}…`) : null));
  }
  const foot: Child[] = [];
  if (c.source_url) foot.push(h('a', { class: 'btn', href: c.source_url, target: '_blank', rel: 'noopener noreferrer' }, 'Open the source'));
  if (extra.onChanges) foot.push(button('See it in the change watch', { onClick: extra.onChanges }));
  return {
    eyebrow: (lane?.families?.length ?? 0) > 1 ? `${lane!.label} · ${human(c.family)}` : human(c.family),
    title: weights ? `${c.version_id}, FY2027 DRG weights${c.version_id.endsWith('CN') ? ' as corrected' : ' as first published'}` : `${lane?.label ?? ''} ${c.label}`.trim(),
    sub: `${b.from != null ? `Applies ${fmtDate(b.from)}` : ''}${b.to != null ? ` to ${fmtDate(b.to - DAY)}` : ''} · recorded ${fd(c.recorded_at)}`,
    tags, body, foot, width: '40rem',
  };
}

function bodyView(body: unknown): HTMLElement {
  if (!body || typeof body !== 'object') return h('p', null, String(body ?? ''));
  const o = body as Record<string, unknown>;
  const rows: Child[] = [];
  const word = (x: unknown): string => (typeof x === 'string' ? human(x) : prose(x));
  // Lists of settings and other enumerations read as names; lists of terms keep the words a provider writes.
  const ENUMS = /^(settings?|facility_types?|families|family|modules?|payers?|scope|kinds?)$/;
  const enumWord = (x: unknown): string => { const w = word(x); return /^[a-z]/.test(w) ? w[0]!.toUpperCase() + w.slice(1) : w; };
  for (const [k, v] of Object.entries(o)) {
    if (k === 'citation' || v == null) continue;
    // The action's words, when the rule has them, instead of its key
    if (k === 'action' && typeof o.action_text === 'string') continue;
    const label = k === 'action_text' ? 'Action' : human(k).replace(/_/g, ' ');
    let val: Child;
    if (Array.isArray(v) && v.some((x) => x && typeof x === 'object')) val = h('ul', { class: 'rh-objs' }, v.slice(0, 8).map((x) => h('li', null, prose(x))), v.length > 8 ? h('li', { class: 'faint' }, `and ${v.length - 8} more`) : null);
    else if (Array.isArray(v)) val = h('span', { class: 'rh-chips' }, v.slice(0, 14).map((x) => h('span', { class: 'rh-chip' }, ENUMS.test(k) ? enumWord(x) : word(x))), v.length > 14 ? h('span', { class: 'faint' }, ` +${v.length - 14}`) : null);
    else if (typeof v === 'object') val = h('ul', { class: 'rh-objs' }, Object.entries(v as Record<string, unknown>).filter(([, b]) => b != null).slice(0, 8).map(([a, b]) => h('li', null, h('b', null, `${keyWords(a)}: `), prose(b, 1).replace(/^\((.*)\)$/, '$1'))));
    else if (typeof v === 'boolean') val = v ? 'yes' : 'no';
    else if (typeof v === 'string' && /^https?:\/\//.test(v)) val = h('a', { href: v, target: '_blank', rel: 'noopener noreferrer' }, host(v) || 'source');
    else val = typeof v === 'string' ? word(v) : String(v);
    rows.push(h('dt', null, label[0]!.toUpperCase() + label.slice(1)), h('dd', null, val));
  }
  return h('dl', { class: 'rh-dl rh-body' }, rows);
}

function diffView(diff: Record<string, unknown> | null): HTMLElement {
  if (!diff) return h('p', { class: 'faint' }, 'A diff needs two versions.');
  const changes = (diff.changes ?? []) as { path: string; op: string; from?: unknown; to?: unknown }[];
  const meta = (diff.meta_changes ?? []) as { field: string; from?: unknown; to?: unknown }[];
  const show = (v: unknown) => prose(v);
  const a = diff.a as { version?: string } | undefined, b = diff.b as { version?: string } | undefined;
  const body = changes.filter((c) => !c.path.startsWith('citation.'));
  const cite = changes.filter((c) => c.path.startsWith('citation.'));
  return h('div', { class: 'rh-diff' },
    h('p', null, body.length ? `${body.length} change${body.length === 1 ? '' : 's'} to the rule's body from ${a?.version} to ${b?.version}.` : `The rule's body is the same in ${a?.version} and ${b?.version}${cite.length ? '; only its citation moved to the new document' : ''}.`),
    body.length ? h('ul', { class: 'rh-dl2' }, body.map((c) => h('li', { class: `op-${c.op}` },
      h('span', { class: 'op' }, c.op), h('span', { class: 'p' }, pathWords(c.path)),
      c.op !== 'added' ? h('span', { class: 'from' }, show(c.from)) : null,
      c.op !== 'removed' ? h('span', { class: 'to' }, show(c.to)) : null))) : null,
    meta.length ? h('div', { class: 'rh-meta' }, meta.filter((m) => ['valid_from', 'valid_to', 'status', 'recorded_at', 'published_on', 'superseded_at'].includes(m.field)).map((m) => {
      const when = (x: unknown) => (typeof x === 'string' && /^\d{4}-\d{2}-\d{2}/.test(x) ? (m.field === 'valid_to' ? lastDay(x) : fd(x)) : x == null ? 'none' : human(String(x)));
      const field = m.field === 'valid_to' ? 'valid until' : m.field.replace(/_/g, ' ');
      return h('span', null, h('b', null, field), ` ${when(m.from)} → ${when(m.to)}`);
    })) : null);
}

function testsView(tests: { test_id: string; case_ref?: string | null; input?: unknown; expected?: unknown }[]): HTMLElement {
  const kv = (o: unknown) => (o && typeof o === 'object' && !Array.isArray(o)
    ? Object.entries(o as Record<string, unknown>).map(([k, v]) => `${keyWords(k)}: ${prose(v, 1).replace(/^\((.*)\)$/, '$1')}`).join(' · ') : prose(o));
  return h('div', { class: 'rh-tests' }, tests.map((t) => {
    const cs = t.case_ref ? CASES[t.case_ref] : undefined;
    return h('div', { class: 'rh-test' },
      h('div', { class: 'rh-test-h' }, h('span', { class: 'rh-test-n' }, testName(t.test_id)),
        cs ? h('a', { href: `#/encounter/${cs.csn}`, class: 'rh-case', title: cs.label }, caseName(t.case_ref!)) : t.case_ref ? h('span', { class: 'faint' }, caseName(t.case_ref)) : null),
      h('div', { class: 'rh-io' }, h('span', { class: 'k' }, 'given'), h('span', null, kv(t.input))),
      h('div', { class: 'rh-io' }, h('span', { class: 'k' }, 'expects'), h('span', null, kv(t.expected))));
  }));
}

export function rulePanel(rule: Rule, opts: { version?: string; diff: Record<string, unknown> | null; impact: Record<string, unknown> | null; reg: Registry }): PanelParts {
  const versions = (rule.versions ?? []) as (RuleVersion & Partial<Clocks> & { tests?: unknown })[];
  const v = versions.find((x) => x.version === opts.version) ?? versions[versions.length - 1];
  const body = (v?.body ?? null) as Record<string, unknown> | null;
  const cite = (body?.citation ?? null) as { document?: string; url?: string; sections?: string[]; pages?: Record<string, number> } | null;
  const tests = Array.isArray(v?.tests) ? (v!.tests as { test_id: string; case_ref?: string | null; input?: unknown; expected?: unknown }[]) : [];
  const caseRefs = [...new Set(tests.map((t) => t.case_ref).filter((x): x is string => !!x && !!CASES[x]))];
  const encounters = (caseRefs.length ? caseRefs : ['c2-emergency', 'c5-births', 'c1-medicine']).map((k) => ({ csn: CASES[k]!.csn, label: CASES[k]!.label, asOf: CASES[k]!.date }));
  const url = cite?.url ?? rule.citation.match(/https?:\/\/\S+/)?.[0]?.replace(/[.,;)]+$/, '') ?? null;
  // A bare link as the citation reads as the site it's on; otherwise the document's name, linked
  const docTitle = cite?.document ?? (/^https?:\/\//.test(rule.citation.trim()) ? citeShort(rule.citation) : rule.citation.split(/\.?\s+https?:\/\//)[0] ?? rule.citation);
  const plainCite = rule.citation.replace(/\s*https?:\/\/\S+/g, '').replace(/[\s.,;]+$/, '').trim();
  const citation = h('div', { class: 'rh-cite' },
    h('p', { class: 'rh-cite-doc' }, url ? h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, docTitle) : docTitle),
    cite?.sections?.length ? h('div', { class: 'rh-chips' }, cite.sections.map((sx) => h('span', { class: 'rh-chip sec' }, `Section ${sx}${cite.pages?.[sx] ? ` · p.${cite.pages[sx]}` : ''}`))) : null,
    plainCite && plainCite !== docTitle ? h('p', { class: 'faint rh-cite-full' }, plainCite) : null);
  const tags: HTMLElement[] = [sourceTag(host(cite?.url ?? rule.citation.match(/https?:\/\/\S+/)?.[0]) || 'Registry', v?.published_on ?? v?.recorded_at ?? null)];
  if (v) tags.push(tag(v.status === 'live' ? 'plain' : 'plain', v.status === 'live' ? 'Live' : v.status));
  if (v?.approved_by) tags.push(tag(/simulated/i.test(v.approved_by) ? 'sim' : 'plain', `Approved by ${v.approved_by.replace(/ \(Simulated\)/, '')}${/simulated/i.test(v.approved_by) ? ' · Simulated' : ''}`));
  const parts: Child[] = [
    sec('Citation', ruleKind(rule), citation),
    v ? sec(`The rule, ${v.version}`, v.status, v.change_note ? h('p', null, v.change_note) : null, bodyView(v.body)) : null,
    sec('Versions and both clocks', `${versions.length}`, h('div', { class: 'rh-vers' }, versions.map((x) => h('div', { class: `rh-ver${x.version === v?.version ? ' on' : ''}` },
      h('b', null, x.version), h('span', null, `applies ${fd(x.valid_from)}${x.valid_to ? ` to ${lastDay(x.valid_to)}` : ', no end date'}`),
      h('span', null, `recorded ${fd(x.recorded_at)}${x.superseded_at ? `, superseded ${fd(x.superseded_at)}` : ''}`),
      h('span', { class: 'faint' }, x.status))))),
    versions.length > 1 ? sec('What changed', 'structured diff', diffView(opts.diff)) : null,
    tests.length ? sec('Tests', `${tests.length}`, testsView(tests)) : null,
    sec('Encounters it changes', '', h('p', { class: opts.impact?.available ? '' : 'faint' }, opts.impact?.message ? plain(String(opts.impact.message)) : opts.reg.live ? 'No count yet.' : 'Counts need the app server.')),
    sec('Reproduce or reprice', 'one encounter', encounterLinks({ encounters, version: v?.version_id, note: 'Opens the encounter replay with these clocks.' })),
  ];
  return {
    eyebrow: `${ruleKind(rule)} · ${moduleName(rule.module)} · ${rule.owner}`,
    title: rule.title,
    sub: cite?.sections?.length ? `Sections ${cite.sections.join(', ')} · ${versions.length} versions` : `${versions.length} version${versions.length === 1 ? '' : 's'}`,
    tags, body: parts,
    foot: cite?.url ? [h('a', { class: 'btn', href: cite.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open the guidelines')] : [],
    width: '40rem',
  };
}

export function proposalPanel(b: Bar, onOpen: () => void): PanelParts {
  const c = b.change!;
  return {
    eyebrow: `${LANES.find((l) => l.id === b.lane)?.label ?? b.lane} · from the change watch`,
    title: c.title,
    sub: `${c.kind === 'expected' ? 'Expected' : 'Proposed'} · would apply from ${fd(c.effective_on)}`,
    tags: [tag(c.kind === 'expected' ? 'plain' : 'proposed', c.kind === 'expected' ? 'Expected' : 'Proposed')],
    body: [sec('What the publisher says', '', h('p', null, c.summary || 'Nothing published yet.')),
      sec('In the registry', '', h('p', null, 'This lane gets a version with both clocks once the publisher posts the final files.'))],
    foot: [button('Open it in the change watch', { kind: 'primary', onClick: onOpen })],
  };
}

/** Every rule of a merged lane valid over one window, each opening its own panel. */
export function groupPanel(b: Bar, onRule: (id: string, version?: string) => void): PanelParts {
  const lane = LANES.find((l) => l.id === b.lane);
  const list = b.members ?? [];
  const froms = list.map((m) => m.from).filter((x): x is number => x != null);
  const first = froms.length ? Math.min(...froms) : null;
  const sameStart = froms.every((x) => x === first);
  const when = `${first == null ? '' : sameStart ? `Applies ${fmtDate(first)}` : `Each from its own date, the earliest ${fmtDate(first)}`}${b.to != null ? ` to ${fmtDate(b.to - DAY)}` : ', no end date'}`;
  const state = b.from != null && b.from > wallNow().getTime() ? 'Applies later' : b.to != null && b.to <= wallNow().getTime() ? 'Past' : 'In force';
  const rows = h('div', { class: 'rh-glist' }, list.map((m) => {
    const cite = citeShort(m.rule?.citation);
    const btn = h('button', { type: 'button', class: 'rh-g', 'data-rule': m.rule?.rule_id ?? '' },
      h('span', { class: 'sec mono' }, m.rv?.version ?? m.label), h('span', { class: 't' }, m.title, cite ? h('small', null, cite) : null));
    btn.addEventListener('click', () => { if (m.rule) onRule(m.rule.rule_id, m.rv?.version); });
    return btn;
  }));
  const c = b.clocks;
  return {
    eyebrow: `${lane?.label ?? b.lane} · ${list.length} ${lane?.noun ?? 'rules'}`,
    title: `${list.length} ${lane?.noun ?? 'rules'}${first != null && sameStart ? ` from ${fmtDate(first)}` : ''}`,
    sub: `${when}${c?.recorded_at ? ` · recorded ${fd(c.recorded_at)}` : ''}`,
    tags: [tag('plain', state)],
    body: [c ? sec('Two clocks', 'the same for each rule here', clocksFigure(c, b.from, b.to), clocksTable(c, b.from, b.to)) : null,
      sec('The rules', String(list.length), rows)],
    foot: null,
    width: '36rem',
  };
}
