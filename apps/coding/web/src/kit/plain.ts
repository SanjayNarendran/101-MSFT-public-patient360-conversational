// Helpers for the plain pages (Overview, Changes, Worklist, About), in Patient 360's look (plain.css). The old kit's
// button(), seg() and tag() emit the old classes; plain pages use these instead.

import './plain.css';
import { h, type Child } from './dom';
import { fmtNum } from './format';

/** The dashed grey tag that marks simulated data. */
export function syn(text = 'Simulated'): HTMLElement {
  return h('span', { class: 'pl-syn', title: 'Made up for the demo: no real patient, claim or payment' }, text);
}

export type ChipTone = 'alert' | 'good' | 'warn' | 'plain';

/** A small bordered label: a status, a kind. */
export function chip(text: string, tone: ChipTone = 'plain', title?: string): HTMLElement {
  return h('span', { class: `pl-chip${tone === 'plain' ? '' : ` ${tone}`}`, title }, text);
}

/** A section: a hairline, a condensed title with a note beside it, then the body. */
export function plainSection(title: string, note: Child, ...body: Child[]): HTMLElement {
  return h('section', { class: 'pl-sec' },
    h('div', { class: 'pl-sec-head' }, h('h2', { class: 'pl-sec-title' }, title), note ? h('span', { class: 'pl-sec-note' }, note) : null),
    ...body);
}

/** A row of buttons with aria-pressed, Patient 360's segmented control. */
export function plainSeg<T extends string>(options: { value: T; label: string; title?: string }[], value: T, onPick: (v: T) => void, label: string): {
  el: HTMLElement; set(v: T): void; value(): T;
} {
  let cur = value;
  const buttons = options.map((o) => {
    const b = h('button', { type: 'button', 'aria-pressed': String(o.value === value), title: o.title, 'data-value': o.value }, o.label);
    b.addEventListener('click', () => { set(o.value); onPick(o.value); });
    return b;
  });
  const set = (v: T) => {
    cur = v;
    buttons.forEach((b, i) => b.setAttribute('aria-pressed', String(options[i]!.value === v)));
  };
  return { el: h('div', { class: 'pl-seg', role: 'group', 'aria-label': label }, buttons), set, value: () => cur };
}

/** Dollars with their direction: under-billed (+, blue) and billed without support (−, red); 0 reads "No change". */
export function moneyEffect(dollars: number | null | undefined, o: { cents?: boolean } = {}): HTMLElement {
  if (dollars == null || !Number.isFinite(dollars)) return h('span', { class: 'pl-faint' }, '–');
  if (Math.abs(dollars) < 0.005) return h('span', { class: 'pl-muted' }, 'No change');
  const v = fmtNum(Math.abs(dollars), o.cents === false ? 'usd' : 'usd_cents');
  return h('span', { class: dollars > 0 ? 'pl-up' : 'pl-down' }, `${dollars > 0 ? '+' : '−'}${v}`);
}

/** An amount for a sentence: no sign (the words say which way), coloured by direction. */
export function moneyWords(dollars: number): HTMLElement {
  return h('span', { class: dollars > 0 ? 'pl-up' : dollars < 0 ? 'pl-down' : 'pl-muted' }, fmtNum(Math.abs(dollars), 'usd_cents'));
}

/** A coding term with its plain meaning on hover. */
export function term(text: string, gloss: string): HTMLElement {
  return h('abbr', { class: 'pl-term', title: gloss }, text);
}

/** Plain meanings of the coding and Epic terms the pages use (DEMO.md: every term is glossed the first time it shows). */
export const TERMS: Record<string, string> = {
  'ICD-10-CM': 'the diagnosis codes',
  'ICD-10-PCS': 'the codes for procedures done in a hospital stay',
  CPT: 'the codes for procedures and visits on professional and outpatient bills',
  HCPCS: 'Medicare’s codes for supplies, drugs and services that CPT doesn’t cover',
  'MS-DRG': 'Medicare’s set of DRGs',
  DRG: 'the payment group for a hospital stay; it sets what an inpatient bill is paid',
  MCC: 'a major complication or comorbidity: a secondary diagnosis that can move a stay to a higher-paying DRG',
  CC: 'a complication or comorbidity: a secondary diagnosis that can move a stay to a higher-paying DRG',
  POA: 'present on admission: whether a diagnosis was there when the patient arrived',
  HCC: 'a long-term condition that raises the risk score a health plan is paid on',
  NCCI: 'Medicare’s edits for codes that aren’t billed together',
  'E/M': 'evaluation and management: the codes for visits',
  HAR: 'the hospital account in Epic that holds a stay’s charges and codes',
  CSN: 'the encounter’s number in Epic',
  MRN: 'the patient’s medical record number',
  PAT_ID: 'the patient’s ID in Epic',
};

const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&');

/** Wrap the first place each term shows under root in an <abbr> with its plain meaning (redone from scratch on each
 *  call), and return the terms found, in the order they first show. Codes such as CC.PP.073 and MS-DRG's "DRG" are left. */
export function glossTerms(root: HTMLElement, terms: Record<string, string> = TERMS): string[] {
  for (const a of [...root.querySelectorAll<HTMLElement>('abbr[data-gloss]')]) a.replaceWith(...a.childNodes);
  root.normalize();
  const keys = Object.keys(terms).sort((a, b) => b.length - a.length);
  const re = new RegExp(`(?<![\\w.-])(${keys.map(esc).join('|')})(?![\\w-]|\\.\\w)`);
  const skip = 'select, option, script, style, abbr, input, textarea, .pl-terms';
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (n.parentElement?.closest(skip) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  });
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  const found: string[] = [];
  for (let node of nodes) {
    if (found.length === keys.length) break;
    for (;;) {
      const m = re.exec(node.data);
      if (!m) break;
      const k = m[1]!;
      const mid = node.splitText(m.index);
      const rest = mid.splitText(k.length);
      if (!found.includes(k)) {
        const ab = h('abbr', { class: 'pl-term', title: terms[k], 'data-gloss': k });
        mid.replaceWith(ab);
        ab.append(mid);
        found.push(k);
      }
      node = rest;
    }
  }
  return found;
}

/** The terms a page uses, each with its plain meaning, for the foot of the page. */
export function termsNote(found: string[], terms: Record<string, string> = TERMS): HTMLElement {
  return h('p', { class: 'pl-terms', hidden: !found.length },
    h('b', null, 'Terms on this page. '),
    found.map((k, i) => [i ? ' · ' : '', h('b', null, k), `: ${terms[k]}`]), found.length ? '.' : '');
}
