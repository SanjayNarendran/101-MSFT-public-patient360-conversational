// What the right panel says about one leak: its encounters with their receipts (the listed ones and the rest add up to the
// leak exactly), each leading with what matters most in it, with plain names beside the codes. A reference encounter
// worth $0 today shows what rides on it under a payer's review as a ladder of DRGs: without the codes, with each code
// added in turn, and the difference they make together.

import { dotted, fmtDate, fmtNum, h, tag, wallNow, type Child } from '../../kit';
import type { EncounterDetail, Finding } from '../../api';
import { partOf, settingLabel, sum, type EncounterM, type LeakM, type Measure, type RiverModel } from './model';

const UNIT: Record<Measure, (v: number) => string> = {
  count: (v) => fmtNum(v),
  dollars: (v) => (v === 0 ? '$0' : `${v > 0 ? '+' : '−'}${fmtNum(Math.abs(v), 'usd')}`),
  quality: (v) => `${fmtNum(v)} entr${v === 1 ? 'y' : 'ies'}`,
};

function figure(m: Measure, v: number): string {
  return m === 'dollars' ? fmtNum(v, 'usd_compact') : fmtNum(v);
}

const SETTING_SHORT: Record<string, string> = {
  inpatient: 'Inpatient', observation: 'Observation', emergency: 'Emergency', outpatient_surgery: 'Outpatient surgery', clinic: 'Clinic',
  births: 'Births', obstetric_inpatient: 'Delivery', newborn: 'Newborn',
};
/** Each finding type in plain words, for the panel's header. */
const TYPE_WORDS: Record<string, string> = {
  missing_documentation: 'no provider statement', query_open: 'a query waiting', documented_not_coded: 'documented but not coded',
  hcc_gap: 'a chronic condition left off', too_vague: 'coded less specifically than documented', coded_unsupported: 'coded without support',
  invalid_for_date: 'invalid on its date', invalid_for_setting: 'invalid in its setting', edit_failure: 'failing a claim edit',
  sequencing: 'in the wrong order', level: 'a visit level the record doesn\'t support', status: 'an admission status the record doesn\'t support',
  poa: 'a present-on-admission flag the record contradicts', record_mismatch: 'records that disagree',
};
const STAGE_WORDS: Record<string, string> = { evidence: 'before documentation', documented: 'at coding', coded: 'after coding', reported: 'at billing' };

/** "Full chart · Medicine" from a reference case's id ("c1-medicine"). */
export function caseName(caseId: string | null): string {
  const part = (caseId ?? '').replace(/^c\d+-?/, '').replace(/-/g, ' ').trim();
  return part ? `Full chart · ${part[0]!.toUpperCase()}${part.slice(1)}` : 'Full chart';
}

export interface LeakPanelHandlers { encounter(e: EncounterM): void }

/** The right panel for a leak. */
export function leakPanel(model: RiverModel, L: LeakM, m: Measure, on: LeakPanelHandlers) {
  const total = L.total[m];
  const dir = L.dominant;
  const tone = dir === 'up' ? 't-blue' : dir === 'down' ? 't-accent' : '';
  const ups = partOf(L, 'up', 'dollars');
  const downs = partOf(L, 'down', 'dollars');

  // By hospital: the leak's receipts, largest first.
  const byH = Object.entries(L.byHospital[m] ?? {}).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const maxH = byH[0]?.[1] ?? 1;
  const hosp = byH.slice(0, 6).map(([id, v]) => h('div', { class: 'sp-bar' },
    h('span', { class: 'nm' }, model.hospitals.get(id) ?? id),
    h('span', { class: 'track' }, h('i', { style: `width:${Math.max(2, (v / maxH) * 100).toFixed(1)}%` })),
    h('span', { class: 'v' }, figure(m, v))));
  const restH = byH.slice(6);

  const row = (e: EncounterM) => {
    const v = e.v[m];
    const el = h('button', { type: 'button', class: `sp-enc${e.reference ? ' ref' : ''}`, 'data-csn': e.csn },
      h('span', { class: 'top' },
        h('span', { class: 'csn' }, e.csn),
        h('span', { class: 'where' }, `${e.hospital} · ${SETTING_SHORT[e.setting] ?? settingLabel(model, e.setting)}${e.discharge ? ` · ${fmtDate(e.discharge).replace(/ 2026$/, '')}` : ''}`),
        h('span', { class: `amt ${e.v.dollars > 0 ? 't-blue' : e.v.dollars < 0 ? 't-accent' : 'faint'}` }, m === 'dollars' ? UNIT.dollars(e.v.dollars) : UNIT[m](v))),
      h('span', { class: 'sum' }, e.summary),
      e.atRisk ? h('span', { class: 'risk' }, '$0 today; ', h('b', null, fmtNum(e.atRisk, 'usd_cents')), ' at risk under a payer review') : null,
      e.reference ? h('span', { class: 'tags' }, tag('plain', caseName(e.caseId)), e.change ? tag('plain', e.change) : null)
        : e.change ? h('span', { class: 'chg mono' }, e.change) : null);
    el.addEventListener('click', () => on.encounter(e));
    return el;
  };
  const refs = L.encounters.filter((e) => e.reference);
  const rest = L.encounters.filter((e) => !e.reference).sort((a, b) => Math.abs(b.v[m]) - Math.abs(a.v[m]));
  const listed = sum(L.encounters.map((e) => Math.abs(e.v[m])));
  const more = L.more ? L.more[m] : Math.max(0, total - listed);
  const moreN = L.more ? L.more.count : Math.max(0, L.total.count - L.encounters.length);
  const ia = m === 'dollars' ? L.ifAnswered : null;

  const body: Child = h('div', { class: 'sp' },
    h('p', { class: 'sp-lede' }, L.description || 'Encounters whose records leave the river here.'),
    m === 'dollars' && ups && downs ? h('p', { class: 'sp-split' },
      h('span', { class: 't-blue' }, `${fmtNum(ups, 'usd_cents')} missed`), ' and ',
      h('span', { class: 't-accent' }, `${fmtNum(downs, 'usd_cents')} billed without support`), ', each encounter repriced once.') : null,
    ia ? h('p', { class: 'sp-cond' }, h('b', null, `Up to ${fmtNum(ia.amount, 'usd_cents')}`),
      ` if providers confirm ${fmtNum(ia.queries)} of ${fmtNum(ia.openQueries)} open queries. Conditional: it isn't in the leak's $0, the gates or any total.`) : null,
    hosp.length ? [h('div', { class: 'eyebrow sp-h' }, 'By hospital'), h('div', { class: 'sp-bars' }, hosp),
      restH.length ? h('div', { class: 'sp-rest' }, `and ${restH.length} more · ${figure(m, restH.reduce((a, [, v]) => a + v, 0))}`) : null] : null,
    refs.length ? [h('div', { class: 'eyebrow sp-h' }, refs.length === 1 ? 'Full chart' : 'Full charts'), refs.map(row)] : null,
    rest.length ? [h('div', { class: 'eyebrow sp-h' }, m === 'dollars' ? 'Largest first' : 'Encounters'), rest.map(row)] : null,
    h('div', { class: 'sp-total' },
      moreN > 0 ? h('div', { class: 'ln' }, h('span', null, `${fmtNum(moreN)} more encounters`), h('span', { class: 'v' }, figure(m, more))) : null,
      h('div', { class: 'ln sum' }, h('span', null, `${fmtNum(L.total.count)} encounters`), h('span', { class: `v ${tone}` }, figure(m, total))),
      h('div', { class: 'note' }, m === 'dollars'
        ? 'Listed encounters and the rest add up to the leak to the cent. Each encounter is repriced once with all its changes.'
        : 'Listed encounters and the rest add up to the leak.')));

  const words = [...new Set(L.types.map((t) => TYPE_WORDS[t]).filter(Boolean))];
  const what = words.length ? `${words[0]![0]!.toUpperCase()}${words[0]!.slice(1)}${words.length > 1 ? `${words.length > 2 ? ', ' + words.slice(1, -1).join(', ') : ''} or ${words[words.length - 1]}` : ''}. ` : '';
  return {
    eyebrow: `Leak · ${STAGE_WORDS[L.from] ?? 'after coding'}`,
    title: h('span', null, h('span', { class: tone }, figure(m, total)), ` ${L.label.charAt(0).toLowerCase()}${L.label.slice(1)}`),
    sub: `${what}${fmtNum(L.total.count)} encounters discharged from ${fmtDate(model.window.from)} to ${fmtDate(model.window.to || wallNow())}.`,
    tags: ['Simulated'],
    body,
    width: '30rem',
  };
}

/** A what-if E1 prices for an encounter (drg.scenarios): the claim under a payer's review, without and with the findings. */
export interface Scenario {
  id: string; label?: string; delta?: number; rule?: { citation?: string; version_id?: string };
  as_billed?: { drg: string; price: number; title?: string }; recomputed?: { drg: string; price: number; title?: string };
  attribution?: { finding_id?: string; code: string; dollars: number; effect?: string; from_drg?: string; to_drg?: string }[];
  family?: { drg: string; title?: string; price: number }[];
}

/** One rung of the ladder: the DRG the claim groups to, its price, and the code that moved it there. */
export interface Rung { drg: string; title: string; price: number; code: string | null; name: string | null }

export interface CardLead {
  /** The sentence a row leads with: the top finding, or the group it heads. */
  sentence: string;
  /** The group's claim dollars, signed. */
  dollars: number;
  /** What rides on the encounter under the top finding's what-if: E1's per-finding dollars_at_risk, summed. */
  atRisk: number;
  scenario: Scenario | null;
  /** The what-if as a ladder: without the codes, then with each code that moves the DRG, in E1's order. */
  ladder: Rung[];
  /** Plain names of the encounter's codes, for the codes in a summary. */
  names: Map<string, string>;
}

const PHRASE: Record<string, string> = {
  documented_not_coded: 'documented but not coded', coded_unsupported: 'coded without support in the record',
  too_vague: 'coded less specifically than the record supports',
};
const num = (x: unknown): number => (typeof x === 'number' && Number.isFinite(x) ? x : 0);
const qualityOf = (f: Finding): number => (f.quality && typeof f.quality === 'object' ? Object.keys(f.quality).length : Math.abs(num(f.quality)));
const scenarioOf = (f: Finding): string | null => (typeof f.at_risk_scenario === 'string' ? f.at_risk_scenario : null);
const round2 = (x: number) => Math.round(x * 100) / 100;

/** Rank an encounter's findings (those of the given types first, when it has any) by claim dollars, then dollars at
 * risk, then quality, and lead with the top one's group: the findings of its type under the same what-if that carry
 * value, most at stake first. ICD-10-CM codes severe sepsis (R65.2-) with each acute organ dysfunction it causes, so an
 * uncoded severe sepsis of the same type frames a group of organ dysfunctions. */
export function cardLead(d: EncounterDetail | null | undefined, types?: string[]): CardLead | null {
  const all = (d?.findings ?? []) as Finding[];
  const mine = types?.length ? all.filter((f) => types.includes(f.type)) : [];
  const fs = mine.length ? mine : all;
  if (!fs.length) return null;
  const ranked = [...fs].sort((a, b) => Math.abs(num(b.dollars_delta)) - Math.abs(num(a.dollars_delta))
    || num(b.dollars_at_risk) - num(a.dollars_at_risk) || qualityOf(b) - qualityOf(a));
  const top = ranked[0]!;
  const scen = scenarioOf(top);
  const valued = (f: Finding) => Math.abs(num(f.dollars_delta)) + num(f.dollars_at_risk) > 0;
  const isSevere = (f: Finding) => (f.code_to ?? '').startsWith('R652');
  const group = ranked.filter((f) => f === top || (f.type === top.type && scenarioOf(f) === scen && valued(f) && !isSevere(f)));
  const severe = fs.find((f) => isSevere(f) && f.type === top.type && f !== top);
  const codes = [...((d?.codes?.suggested ?? []) as { code: string; label?: string }[]), ...((d?.codes?.final ?? []) as { code: string; label?: string }[])];
  const names = new Map<string, string>();
  for (const c of codes) if (c.label && !names.has(c.code)) names.set(c.code, c.label);
  const label = (f: Finding) => names.get(f.code_to ?? '');
  let sentence = withNames(firstSentences(top.summary, 240), names);
  if (PHRASE[top.type] && group.every(label)) {
    const nm = group.map((f, i) => shortName(label(f)!, i > 0 || !!severe));
    if (severe && label(severe) && group.some((f) => ORGAN_DYSFUNCTION.some((p) => (f.code_to ?? '').startsWith(p)))) {
      sentence = `${shortName(label(severe)!, false)} with ${listOf(nm)} is ${PHRASE[top.type]}.`;
    } else if (group.length > 1) {
      sentence = `${listOf(nm)} are ${PHRASE[top.type]}.`;
    }
  }
  const scenarios = (d?.drg as { scenarios?: Scenario[] } | undefined)?.scenarios ?? [];
  const scenario = (scen && scenarios.find((s) => s.id === scen)) || null;
  const atRisk = scen ? round2(sum(all.filter((f) => scenarioOf(f) === scen).map((f) => num(f.dollars_at_risk)))) : 0;
  return { sentence, dollars: round2(sum(group.map((f) => num(f.dollars_delta)))), atRisk, scenario, ladder: ladderOf(scenario, names), names };
}

/** The what-if's ladder: the claim without the codes, then each code that moves its DRG, with that DRG's price. The order
 * is E1's (CCs before MCCs), so each rung is one code on top of the ones before; the difference is what they make together. */
function ladderOf(sc: Scenario | null, names: Map<string, string>): Rung[] {
  if (!sc?.as_billed || !sc.recomputed) return [];
  const fam = new Map((sc.family ?? []).map((f) => [f.drg, f]));
  const title = (drg: string, fallback?: string) => fam.get(drg)?.title ?? fallback ?? '';
  const rungs: Rung[] = [{ drg: sc.as_billed.drg, title: title(sc.as_billed.drg, sc.as_billed.title), price: sc.as_billed.price, code: null, name: null }];
  for (const a of sc.attribution ?? []) {
    if (!(num(a.dollars) > 0) || !a.to_drg) continue;
    const price = fam.get(a.to_drg)?.price ?? round2(rungs[rungs.length - 1]!.price + a.dollars);
    rungs.push({ drg: a.to_drg, title: title(a.to_drg), price, code: a.code, name: names.get(a.code) ?? null });
  }
  const last = rungs[rungs.length - 1]!;
  if (rungs.length === 1 || last.drg !== sc.recomputed.drg) rungs.push({ drg: sc.recomputed.drg, title: title(sc.recomputed.drg, sc.recomputed.title), price: sc.recomputed.price, code: null, name: null });
  return rungs;
}

/** Acute organ dysfunctions coded with severe sepsis: encephalopathy, kidney injury, respiratory failure, DIC and other
 * coagulopathy, hepatic failure, shock and hypotension, thrombocytopenia, acidosis. */
const ORGAN_DYSFUNCTION = ['G934', 'N17', 'J96', 'D65', 'D688', 'D689', 'K72', 'R57', 'I95', 'D696', 'E872'];

/** A listed encounter leads with its finding in plain words, and a reference worth $0 today shows its ladder. */
export function leadRow(row: HTMLElement, lead: CardLead): void {
  const s = row.querySelector('.sum');
  if (s) s.textContent = lead.sentence;
  if (!(lead.atRisk > 0) || lead.dollars) return;
  const sc = lead.scenario;
  const risk = h('span', { class: 'risk' }, '$0 today; ', h('b', null, fmtNum(lead.atRisk, 'usd_cents')), ` ${scenarioWords(sc)}.`);
  const ladder = lead.ladder.length > 1 ? h('span', { class: 'ladder', role: 'table', 'aria-label': 'The claim under that review' },
    lead.ladder.map((r, i) => h('span', { class: `rung${i === lead.ladder.length - 1 ? ' last' : ''}`, role: 'row' },
      h('span', { class: 'drg' }, `DRG ${r.drg}`),
      h('span', { class: 'why' }, i === 0 ? 'without these codes' : r.code ? ['with ', h('span', { class: 'mono' }, dotted(r.code)), r.name ? ` ${shortName(r.name, true)}` : ''] : 'with them'),
      h('span', { class: 'p' }, fmtNum(r.price, 'usd_cents')))),
    h('span', { class: 'rung tot', role: 'row' }, h('span', { class: 'drg' }), h('span', { class: 'why' }, 'together'),
      h('span', { class: 'p t-blue' }, `+${fmtNum(round2(lead.ladder[lead.ladder.length - 1]!.price - lead.ladder[0]!.price), 'usd_cents')}`))) : null;
  const old = row.querySelector('.risk');
  if (old) old.replaceWith(risk); else s?.after(risk);
  row.querySelector('.ladder')?.remove();
  if (ladder) risk.after(ladder);
}

/** "if the plan removes sepsis on review", from the what-if's label. */
function scenarioWords(sc: Scenario | null): string {
  const l = sc?.label?.trim();
  return l ? l[0]!.toLowerCase() + l.slice(1).replace(/\.$/, '') : 'under a payer review';
}

/** "J96.01 (acute respiratory failure with hypoxia) is documented…": each code in a summary gets its plain name once. */
function withNames(text: string, names: Map<string, string>): string {
  let out = text;
  for (const [code, label] of names) {
    const d = dotted(code);
    const at = out.indexOf(d);
    if (at < 0 || out.slice(at + d.length, at + d.length + 2) === ' (' || out[at - 1] === '(') continue;
    out = `${out.slice(0, at + d.length)} (${shortName(label, true)})${out.slice(at + d.length)}`;
  }
  return out;
}

/** A code's label as a name in a sentence: "Acute kidney failure, unspecified" is "acute kidney failure". */
function shortName(label: string, lower: boolean): string {
  const s = label.split(',')[0]!.replace(/\s+without\s.*$/i, '').trim();
  return lower && /^[A-Z][a-z]/.test(s) ? s[0]!.toLowerCase() + s.slice(1) : s;
}

function listOf(xs: string[]): string {
  return xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`;
}

/** As many whole sentences as fit in max characters (at least the first). */
function firstSentences(text: string, max: number): string {
  let out = '';
  for (const s of (text ?? '').split(/(?<=[.!?])\s+/)) {
    if (out && out.length + s.length + 1 > max) break;
    out += (out ? ' ' : '') + s;
  }
  return out;
}
