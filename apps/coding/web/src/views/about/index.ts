// #/about: what the coding command center is, for someone who doesn't code for a living. What it does, where its data
// comes from, how it decides, what is simulated in this demo, and the terms it uses.

import './about.css';
import { api } from '../../api';
import { fmtDate, h, plainSection, syn, type Child } from '../../kit';
import { GLOSSARY, termPattern } from '../changesplain/glossary';
import { defineView, type ViewContext } from '../types';
import { viewSnapshot } from '../snapshots';

/** The accuracy lab's figures (GET /api/accuracy), or the snapshot of them without an app server. */
interface Metric { value: number | null; numerator: number | null; denominator: number | null }
interface Accuracy {
  label?: string;
  published_note?: string;
  run?: { created_ts?: string; model?: string; challenge_cases?: number; held_out_cases?: number; reader?: { model?: string } };
  metrics?: { challenge?: Record<string, Record<string, Metric>> };
}
async function loadAccuracy(): Promise<Accuracy | null> {
  if (api.state.mode === 'live') {
    try {
      const r = await fetch(new URL('accuracy', api.state.base).href, { headers: { accept: 'application/json' } });
      if (r.ok && !r.headers.get('x-ccc-offline')) return (await r.json()) as Accuracy;
    } catch { /* the snapshot */ }
  }
  return await viewSnapshot('about/accuracy') as Accuracy;
}

const PAGES: Record<string, string> = { Changes: '#/changes', Worklist: '#/worklist', 'Rules and sources': '#/library' };
const STEPS: [string, string, string][] = [
  ['Watches the sources',
    'The publishers\' pages, feeds and files are checked on a schedule: CMS, the AMA, CDC, NC Medicaid and the payers, with their newsletters for the few that don\'t allow automatic checks. Each change is read, dated as the publisher dates it, and matched to what it touches here.',
    'Changes'],
  ['Keeps the rules by date',
    'Every code set, table and rule is kept with two dates: when it applies, and when we learned of it. Any bill can be checked again with the rules of its own day, or repriced under today\'s.',
    'Rules and sources'],
  ['Checks each encounter',
    'The codes on each hospital account and professional claim are compared with what the record supports: notes, the doctor-patient conversation, labs, vitals, medicines and orders.',
    'Worklist'],
  ['Explains each mismatch',
    'In plain words, with what it does to payment and to quality reporting, and the references it rests on: the guideline section, the payer policy, the quote from the note or the conversation, the lab and its time.',
    'Worklist'],
  ['Prepares the Epic action',
    'A coding work queue item, a query to the physician in In Basket, a claim edit, or a correction to a quality measure or a birth certificate. A person reviews it and approves it before anything changes in Epic.',
    'Worklist'],
];

const DRIVES: [string, string][] = [
  ['Payment', 'A hospital stay is paid by its DRG (diagnosis-related group), which its diagnoses and procedures decide. A physician visit is paid by its CPT codes (the AMA\'s procedure and visit codes) under the fee schedule. A missed complication or an unsupported code changes what is paid.'],
  ['Quality reporting', 'Quality measures and public reports count patients by their codes: a complication coded as present on admission, or not, changes a hospital\'s results.'],
  ['Risk adjustment', 'Medicare Advantage plans are paid more for sicker patients, recognised through HCC (hierarchical condition category) diagnoses. A condition that is treated but not coded understates the patient\'s risk.'],
  ['State reporting', 'Birth certificates and the state\'s hospital discharge data are filled from the same record and codes, on deadlines.'],
];

const EPIC: [string, string][] = [
  ['Patients and encounters', 'PATIENT, PAT_ENC, PAT_ENC_HSP, EPISODE'],
  ['Diagnoses and problems', 'PAT_ENC_DX, PROBLEM_LIST'],
  ['Orders, results and medicines', 'ORDER_PROC, ORDER_RESULTS, ORDER_MED and administrations'],
  ['Vitals', 'Flowsheets (IP_FLWSHT_REC, IP_FLWSHT_MEAS)'],
  ['Notes and conversations', 'Clinical notes (HNO_INFO and note text); ambient transcripts of the doctor-patient conversation, filed as documents on the encounter'],
  ['Hospital billing', 'HSP_ACCOUNT (the account and its final DRG), HSP_ACCT_DX_LIST (diagnoses with present-on-admission), HSP_ACCT_PX_LIST, HSP_ACCT_CPT_CODES, HSP_TRANSACTIONS'],
  ['Professional billing', 'ARPB_TRANSACTIONS and the claims'],
];

const PUBLIC: [string, string][] = [
  ['CMS', 'The yearly inpatient, outpatient and physician payment rules (with the MS-DRG weights), ICD-10-PCS, HCPCS each quarter, the NCCI edits, the Medicare Code Editor, the HCC risk adjustment mappings and the eCQM specifications'],
  ['AMA', 'The CPT code set, published each January, and its interim releases'],
  ['CDC (NCHS)', 'ICD-10-CM and its official coding guidelines, each October; birth certificate specifications'],
  ['NC Medicaid', 'Provider bulletins, fee schedules and clinical coverage policies'],
  ['Payers', 'Provider bulletins and payment policies from Blue Cross NC, UnitedHealthcare, Aetna, Cigna, AmeriHealth Caritas, Carolina Complete Health and Healthy Blue'],
  ['Quality and clinical bodies', 'The Joint Commission, AHRQ, ACOG and SMFM, for measure specifications and clinical definitions'],
];

const SIMULATED: string[] = [
  'The patients, their encounters, notes, conversations, labs and medicines. They are made up in Epic\'s shape; no real patient is in this demo.',
  'The bills and the dollars: claims are priced with the published Medicare rates and the rules here, on made-up encounters.',
  'Counts across the hospitals (encounters, accounts, maternity episodes) come from a made-up population.',
  'The Epic actions: prepared and approved here, never sent to an Epic system.',
  'Who marked a readiness step done, and the days a release reached our systems.',
];

const REAL: string[] = [
  'The code sets, the coding guidelines and the payment tables, as published.',
  'The changes on the Changes page: fetched from each publisher, with its own dates and words.',
  'The rules each finding rests on, with their sections and sources.',
];

const METHODS: [string, string][] = [['rules_only', 'Rules only'], ['llm_only', 'AI only'], ['hybrid', 'Rules and AI reader (this system)'], ['final_codes', 'The codes as billed']];
const ROWS: [string, string, 'count' | 'pct', boolean][] = [
  ['planted_errors_detected', 'Planted errors found', 'count', true],
  ['code_precision', 'Codes the record supports', 'pct', true],
  ['codes_without_provider_evidence', 'Codes resting on a lab, a vital sign or a nursing note instead of a provider\'s statement', 'count', false],
  ['invalid_codes', 'Codes that aren\'t valid on the date', 'count', false],
  ['clean_charts_with_a_false_alarm', 'Charts without errors flagged by mistake', 'count', false],
  ['drg_match', 'Hospital stays grouped to the right DRG', 'count', true],
];

/** The accuracy lab's comparison on its synthetic challenge set: rules only, the AI only, the two together, and the codes
 *  as billed, said plainly. */
function accuracyView(acc: Accuracy | null): HTMLElement {
  const c = acc?.metrics?.challenge;
  const head = h('div', { class: 'pl-sec-head' }, h('h2', { class: 'pl-sec-title' }, 'How accurate it is'), h('span', { class: 'pl-sec-note' }, 'measured on made-up charts ', syn()));
  if (!c) return h('section', null, head, h('p', { class: 'pl-faint' }, 'The accuracy lab hasn\'t published a run yet.'));
  const cell = (m: Metric | undefined, kind: 'count' | 'pct') => {
    if (!m || m.value == null) return '–';
    if (kind === 'pct') return `${Math.round(m.value * 100)}%`;
    const n = m.numerator ?? m.value;
    return m.denominator && m.denominator < 200 ? `${n} of ${m.denominator}` : String(n);
  };
  const cases = acc?.run?.challenge_cases ?? c.rules_only?.cases?.value ?? null;
  const planted = c.hybrid?.planted_errors_detected?.denominator ?? null;
  const ai = c.llm_only, hy = c.hybrid;
  return h('section', null, head,
    h('p', null, `The accuracy lab runs each approach on ${cases ?? 'a set of'} made-up charts written for testing, ${planted ? `with ${planted} coding errors planted in them, ` : ''}and scores what each one finds and what it gets wrong.`),
    h('table', { class: 'pl-tbl ab-acc' },
      h('thead', null, h('tr', null, h('th', null, ''), ...METHODS.map(([, l]) => h('th', { class: 'r' }, l)))),
      h('tbody', null, ROWS.map(([k, label, kind]) => h('tr', null, h('td', null, label), ...METHODS.map(([m]) => h('td', { class: `r${m === 'hybrid' ? ' ab-hy' : ''}` }, cell(c[m]?.[k], kind))))))),
    h('p', { class: 'ab-read' },
      ai && hy ? `The AI alone finds more of the planted errors (${ai.planted_errors_detected?.numerator ?? '–'} against ${hy.planted_errors_detected?.numerator ?? '–'}), but it writes codes a coder couldn't defend: ${ai.codes_without_provider_evidence?.numerator ?? '–'} rest on a lab, a vital sign or a nursing note, ${ai.invalid_codes?.numerator ?? '–'} aren't valid codes, and it flagged ${ai.clean_charts_with_a_false_alarm?.numerator ?? '–'} of ${ai.clean_charts_with_a_false_alarm?.denominator ?? '–'} clean charts. That is why the AI only reads here, and a person approves.` : null),
    h('p', { class: 'ab-small' }, 'These are synthetic results. ', acc?.published_note ?? '',
      acc?.run?.created_ts ? ` Run of ${fmtDate(acc.run.created_ts.slice(0, 10))}.` : ''));
}

/** Text with each glossary term's first appearance on the page underlined, its meaning on hover. */
function glosser(): (text: string) => Child[] {
  const seen = new Set<string>();
  return (text) => {
    const hits: { at: number; t: string }[] = [];
    for (const t of Object.keys(GLOSSARY)) {
      if (seen.has(t)) continue;
      const m = termPattern(t).exec(text);
      if (m && !hits.some((x) => m.index < x.at + x.t.length && x.at < m.index + t.length)) hits.push({ at: m.index, t });
    }
    hits.sort((a, b) => a.at - b.at);
    const out: Child[] = [];
    let i = 0;
    for (const x of hits) {
      out.push(text.slice(i, x.at), h('abbr', { class: 'pl-term', title: GLOSSARY[x.t] }, x.t));
      seen.add(x.t);
      i = x.at + x.t.length;
    }
    out.push(text.slice(i));
    return out;
  };
}

export default defineView({
  id: 'about',
  title: 'About',
  plain: true,
  async mount(ctx: ViewContext) {
    const page = ctx.page;
    const g = glosser();
    const modelLine = h('p', { class: 'ab-small' });
    // On this page: each section by name, and the rules and sources page
    const toc = h('nav', { class: 'ab-toc', 'aria-label': 'On this page' });
    const accSec = plainSection('How accurate it is', h('span', null, 'measured on made-up charts ', syn()), h('p', { class: 'pl-faint' }, 'Reading the accuracy lab\'s results…'));
    const terms = Object.entries(GLOSSARY).sort((a, b) => a[0].localeCompare(b[0], 'en', { sensitivity: 'base' }));
    page.append(
      h('header', { class: 'ab-head' },
        h('div', { class: 'pl-eyebrow' }, 'About this application'),
        h('h1', { class: 'pl-h1' }, 'Coding command center'),
        h('p', { class: 'pl-lede ab-lede' },
          'It checks that the codes on each patient encounter match what the record supports, and keeps the coding rules current as regulators and payers change them. ',
          'Each finding comes with the evidence and the rule it rests on, and a person approves every change before it reaches Epic.'),
        toc),

      plainSection('Why the codes matter', 'four things depend on them',
        h('p', null, 'Every diagnosis and procedure in a patient\'s record is translated into codes. The codes, more than the notes, are what payers, regulators and the state read.'),
        h('table', { class: 'pl-tbl ab-tbl' }, h('tbody', null, DRIVES.map(([k, v]) => h('tr', null, h('th', { scope: 'row' }, k), h('td', null, g(v)))))),
        h('p', { class: 'ab-after' }, ...g('The rules behind the codes change all the time. CDC and CMS release new diagnosis and inpatient procedure codes each October; the AMA releases new CPT codes each January; CMS updates HCPCS codes every quarter and its payment rules every year; payers send bulletins every month. A coding team has to follow all of them, each from the right date.'))),

      plainSection('What it does', 'five steps, from the publisher to Epic',
        h('ol', { class: 'ab-steps' }, STEPS.map(([t, d, where], i) =>
          h('li', null, h('span', { class: 'ab-n' }, String(i + 1)),
            h('div', null, h('h3', null, t), h('p', null, g(d)),
              h('p', { class: 'ab-where' }, 'See it on ', h('a', { class: 'pl-link', href: PAGES[where] ?? '#/about' }, where),
                where === 'Worklist' && i === 3 ? ', and in the patient\'s Coding tab in Patient 360' : '')))))),

      plainSection('How it decides', 'two paths, and a person at the end',
        h('div', { class: 'ab-paths' },
          h('div', null, h('h3', null, 'The rules engine'),
            h('p', null, ...g('Fixed rules, the same answer every time for the same record and the same rules. It turns a provider\'s statements into codes with the ICD-10-CM Alphabetic Index, its Tabular List and the Official Guidelines; applies the claim edits (NCCI and the Medicare Code Editor); groups each hospital stay into its MS-DRG and prices it; applies the payers\' policies; and checks the quality measures.')),
            h('p', { class: 'ab-small' }, 'Every rule names its source and section, and keeps its dates. ', h('a', { class: 'pl-link', href: '#/library' }, 'See every rule and source'))),
          h('div', null, h('h3', null, 'The AI reader'),
            h('p', null, 'A language model, reached through the GitHub Copilot SDK, reads signed notes and conversation transcripts. It returns only the exact words that name a condition, with its status: present, absent, possible, in the past, or in the family.'),
            h('p', null, 'It never assigns a code. An answer with a code in it is dropped, and every quote is checked word for word against the document; a quote that isn\'t there is dropped too.'),
            modelLine)),
        h('dl', { class: 'ab-how' },
          h('dt', null, 'Labs and vitals start a question'),
          h('dd', null, 'A clinical indicator, such as a lactate level or a blood pressure, can only start a query to the physician. It never adds a code: a condition is coded when a provider documents it.'),
          h('dt', null, 'Every finding is cited'),
          h('dd', null, 'A mismatch lists what it rests on: the guideline section, the policy, the note and the sentence, the transcript turn, the lab and its time. Each reference opens the evidence.'),
          h('dt', null, 'A person approves'),
          h('dd', null, 'The system prepares the Epic action; a coder, a clinical documentation specialist or a billing analyst reviews it and approves it. Epic changes only after that approval.'))),

      accSec,

      plainSection('Where the data comes from', 'Epic, and public sources',
        h('div', { class: 'ab-two' },
          h('div', null, h('h3', null, 'From Epic'),
            h('p', null, 'Epic Clarity, the reporting copy of the Epic record. The tables use Clarity\'s own names.'),
            h('dl', { class: 'pl-kv ab-kv' }, EPIC.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, g(v))]))),
          h('div', null, h('h3', null, 'From public sources'),
            h('p', null, 'Fetched from each publisher on a schedule; a page that forbids automatic checks is followed by its email newsletter.'),
            h('dl', { class: 'pl-kv ab-kv' }, PUBLIC.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, g(v))]))))),

      plainSection('What is simulated in this demo', h('span', null, 'marked ', syn(), ' wherever it appears'),
        h('div', { class: 'ab-two' },
          h('div', null, h('h3', null, 'Simulated'), h('ul', { class: 'ab-list' }, SIMULATED.map((x) => h('li', null, x)))),
          h('div', null, h('h3', null, 'Real'), h('ul', { class: 'ab-list' }, REAL.map((x) => h('li', null, x)))))),

      plainSection('Glossary', `${terms.length} terms`,
        h('dl', { class: 'ab-gloss' }, terms.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, v)]))),
    );
    const secs = [...page.querySelectorAll<HTMLElement>('.pl-sec')];
    toc.append(...secs.map((sec, i) => {
      const name = sec.querySelector('.pl-sec-title')?.textContent ?? '';
      const b = h('button', { type: 'button', class: 'ab-toc-b', 'data-sec': String(i) }, name);
      b.addEventListener('click', () => page.querySelectorAll<HTMLElement>('.pl-sec')[i]?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
      return b;
    }), h('a', { class: 'pl-link ab-toc-l', href: '#/library' }, 'Rules and sources'));
    const acc = await loadAccuracy();
    if (ctx.signal.aborted) return;
    const model = acc?.run?.reader?.model ?? acc?.run?.model ?? 'claude-sonnet-5.5';
    modelLine.replaceChildren(`The model is set in the reader (ccc/reader); today it is ${model}.`);
    accSec.replaceChildren(...accuracyView(acc).childNodes);
  },
});
