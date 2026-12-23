// The Worklist (#/worklist): the code mismatches on the demo patients as an operational queue, grouped by patient and,
// under each, by episode. One row per finding: the encounter and its account, the claim it is on, what's wrong in plain
// words, critical and why, the payment effect, where it stands, who acts and the Epic action that fixes it. The patient,
// the episode, the encounter and the claim open in Patient 360's Coding tab. A row opens to the plain "why" and the
// references it rests on, with its actions (approve, send, retry through the actions API). #/worklist?f=<finding id>
// opens a finding; ?patient=, ?critical=1, ?urgent=1 and ?status= set the filters. Live, the page reads the data again
// every few seconds (?refresh=<seconds>) and on the stream's events, so its counts follow the server's.

import './worklist.css';
import { append, fmtDate, fmtNum, glossTerms, h, moneyEffect, plainSeg, syn, termsNote, wallNow, type Child } from '../../kit';
import { isFixtureAnswer, type ActionVerb } from '../../api';
import { saveStep } from '../../snapshot';
import { defineView, type Route } from '../types';
import {
  actionsOf, byUrgency, claimOf, daysUntil, deadlineOf, episodeSpan, foundLabel, inDays, keepLive, libraryLink, p360Link, readAction,
  readFinding, refreshSeconds, rowsOf, sentLabel, stageOf, statusText, stepOf, withSavedSteps, type Citation, type Code,
  type DemoAction, type Finding,
  type QueryText, type Stage,
} from './model';

type StatusFilter = 'open' | Stage | 'all';
type Show = 'all' | 'critical' | 'urgent';
interface Filters { patient: string; show: Show; status: StatusFilter }
interface Row { f: Finding; acts: DemoAction[]; main: DemoAction | undefined; due: { date: string; label: string } | null; stage: Stage }
interface EpisodeGroup {
  id: string; label: string; first: string; last: string; own: boolean; ongoing: boolean; next: string; open: number; critical: number; rows: Row[];
}
interface PatientGroup { id: string; name: string; mrn: string; open: number; critical: number; urgent: number; net: number; episodes: EpisodeGroup[] }

/** The table's columns; the patient and episode head their groups. */
const COLS = ['encounter', 'claim', 'wrong', 'critical', 'pay', 'status', 'who', 'epic'];

/** The shown rows by patient, then episode. Each group's counts are its own open findings, as Patient 360 counts them,
 *  whatever the filters show. Patients with the most critical come first, then by name; within a patient, episodes
 *  with critical findings, then the earliest; within an episode, the rows keep the queue's order (critical first). */
function groupsOf(all: Row[], shown: Row[]): PatientGroup[] {
  const pats = new Map<string, PatientGroup>();
  const eps = new Map<string, EpisodeGroup>();
  const key = (f: Finding) => `${f.patId}|${f.episodeId || f.episode}`;
  for (const { f } of all) {
    let p = pats.get(f.patId);
    if (!p) pats.set(f.patId, (p = { id: f.patId, name: f.patient || f.patId, mrn: f.mrn, open: 0, critical: 0, urgent: 0, net: 0, episodes: [] }));
    let e = eps.get(key(f));
    if (!e) {
      // The episode's own span, as Patient 360 shows it; without one, the dates of the encounters listed here.
      const span = episodeSpan(f);
      eps.set(key(f), (e = { id: f.episodeId, label: f.episode, first: span.start || f.date, last: span.start ? span.end : f.date,
        own: !!span.start, ongoing: span.ongoing, next: span.next, open: 0, critical: 0, rows: [] }));
      p.episodes.push(e);
    }
    if (!e.own && f.date && (!e.first || f.date < e.first)) e.first = f.date;
    if (!e.own && f.date && f.date > e.last) e.last = f.date;
    if (!f.isOpen) continue;
    p.open++; e.open++;
    if (f.critical) { p.critical++; e.critical++; }
    if (f.urgency) p.urgent++;
    p.net += f.dollars ?? 0;
  }
  for (const r of shown) eps.get(key(r.f))?.rows.push(r);
  return [...pats.values()]
    .map((p) => ({ ...p, net: Math.round(p.net * 100) / 100,
      episodes: p.episodes.filter((e) => e.rows.length).sort((a, b) => b.critical - a.critical || a.first.localeCompare(b.first)) }))
    .filter((p) => p.episodes.length)
    .sort((a, b) => b.critical - a.critical || a.name.localeCompare(b.name));
}

/** An episode's span as Patient 360 writes it: "2–3 Dec 2026", "14 May to 12 Dec 2026", "14 May 2026 to 20 Jan 2027",
 *  one date, or for an open episode "14 May 2026 to now". */
function spanOf(first: string, last: string, ongoing = false): string {
  if (!first) return '';
  if (ongoing) return `${fmtDate(first)} to now`;
  if (!last || last === first) return fmtDate(first);
  if (first.slice(0, 7) === last.slice(0, 7)) return `${Number(first.slice(8, 10))}–${fmtDate(last)}`;
  return `${first.slice(0, 4) === last.slice(0, 4) ? fmtDate(first).replace(/ \d{4}$/, '') : fmtDate(first)} to ${fmtDate(last)}`;
}

const ext = () => h('span', { class: 'wl-ext', 'aria-hidden': 'true' }, ' ↗');

const STATUS_OPTIONS: { value: StatusFilter; label: string; title: string }[] = [
  { value: 'open', label: 'Open', title: 'Not resolved yet: the code mismatches Patient 360 counts' },
  { value: 'todo', label: 'To do', title: 'Waiting for someone here to approve, send or fix' },
  { value: 'underway', label: 'Under way', title: 'Approved or sent, waiting on a physician, the payer or another system' },
  { value: 'done', label: 'Done', title: 'Settled' },
  { value: 'all', label: 'All', title: 'Every finding on the demo patients' },
];

/** The buttons a row offers, from the action's verbs. Withdraw and reverse stay in the opened row. */
const VERBS: { verb: ActionVerb; label: string; primary?: boolean }[] = [
  { verb: 'approve', label: 'Approve', primary: true },
  { verb: 'submit', label: 'Send', primary: true },
  { verb: 'retry', label: 'Retry', primary: true },
];
const MORE_VERBS: { verb: ActionVerb; label: string }[] = [
  { verb: 'withdraw', label: 'Withdraw' },
  { verb: 'reverse', label: 'Reverse' },
];

const CITE_KIND: Record<string, string> = {
  guideline: 'Coding guideline', coding_guideline: 'Coding guideline', payer_policy: 'Payer policy', cms_rule: 'CMS rule', rule: 'Rule',
  clinical_criteria: 'Clinical criteria', note: 'Note', note_quote: 'Note', transcript: 'Visit recording', transcript_turn: 'Visit recording',
  lab: 'Lab result', vital: 'Vital sign', med: 'Medicine given', medication: 'Medicine given', order: 'Order', claim: 'Claim line',
  record: 'Record', code_set: 'Code set', ncci: 'Edit table', quality_measure: 'Quality measure', vital_records: 'Vital records',
  other: 'Record',
};

const readFilters = (q: URLSearchParams, f?: Filters): Filters => ({
  patient: q.get('patient') ?? f?.patient ?? '',
  show: q.has('critical') || q.has('urgent')
    ? q.get('critical') === '1' ? 'critical' : q.get('urgent') === '1' ? 'urgent' : 'all'
    : f?.show ?? 'all',
  status: (STATUS_OPTIONS.some((o) => o.value === q.get('status')) ? q.get('status') : f?.status ?? 'open') as StatusFilter,
});

function codeList(list: Code[], empty: string): HTMLElement {
  if (!list.length) return h('p', { class: 'pl-faint wl-codes-empty' }, empty);
  return h('ul', { class: 'wl-codes' }, list.map((c) => h('li', null,
    h('span', { class: 'pl-mono' }, c.code), ' ', h('span', null, c.name || ''), c.poa ? h('span', { class: 'pl-faint' }, ` · POA ${c.poa}`) : null)));
}

/** A reference: a rule or a code set opens on the Rules and sources page (its published source beside it); a quote, a
 *  result or a claim line shows what it says, with its time. */
function citeItem(c: Citation): HTMLElement {
  const kind = CITE_KIND[c.kind] ?? c.kind.replace(/_/g, ' ');
  const lib = libraryLink(c);
  const name = c.label || c.ref;
  const text = `${name}${c.version && !name.includes(c.version) ? ` (${c.version})` : ''}`;
  const label: Child = lib
    ? h('a', { class: 'pl-link', href: lib, 'data-rule': c.ruleId || null, 'data-version': c.versionId || null }, text)
    : c.href
      ? h('a', { class: 'pl-link', href: c.href, target: '_blank', rel: 'noreferrer' }, text)
      : h('span', null, text);
  const when = c.time ? fmtWhen(c.time) : '';
  return h('li', { 'data-kind': c.kind },
    h('span', { class: 'wl-cite-kind' }, kind),
    h('span', { class: 'wl-cite-body' }, label,
      c.ref && c.label && !c.label.includes(c.ref) ? h('span', { class: 'pl-faint' }, ` · ${c.ref}`) : null,
      c.value ? h('span', { class: 'wl-cite-value' }, ` ${c.value}`) : null,
      when ? h('span', { class: 'pl-faint' }, ` · ${when}`) : null,
      c.url ? [' ', h('a', { class: 'pl-link wl-src', href: c.url, target: '_blank', rel: 'noreferrer' }, 'source ↗')] : null,
      c.quote ? h('q', { class: 'wl-quote' }, c.quote) : null,
      c.detail && !c.quote && c.detail !== c.value ? h('span', { class: 'wl-cite-detail' }, c.detail) : null));
}

/** "2026-11-24T14:12" → "24 Nov 2:12 PM"; a date alone → "24 Nov 2026". */
function fmtWhen(t: string): string {
  const d = new Date(t.length <= 10 ? `${t}T00:00:00` : t);
  if (Number.isNaN(d.getTime())) return t;
  if (t.length <= 10) return fmtDate(t);
  const hh = d.getHours(), mm = String(d.getMinutes()).padStart(2, '0');
  return `${d.getDate()} ${d.toLocaleString('en-US', { month: 'short' })} ${(hh % 12) || 12}:${mm} ${hh < 12 ? 'AM' : 'PM'}`;
}

/** The account, under the encounter: the HAR, and in plain words where the finding is billed when that says more (a
 *  physician's professional claim, or a clinic visit with no hospital account at all), in Patient 360's words. */
function accountLine(f: Finding): Child {
  const plainHar = f.account && f.har && f.account.replace(/\s+/g, ' ').trim() === `Hospital account ${f.har}`;
  if (f.har) return [h('span', { class: 'sub' }, 'HAR ', h('span', { class: 'pl-mono' }, f.har)), f.account && !plainHar ? h('span', { class: 'sub wl-acct' }, f.account) : null];
  // The Claim column names the professional claim, so here it is the account it is billed apart from; the full words
  // (Patient 360's) stay on the line's title.
  const apart = /billed apart from hospital account (\d+)/i.exec(f.account);
  if (apart) return h('span', { class: 'sub wl-acct', title: f.account }, 'Billed apart from HAR ', h('span', { class: 'pl-mono' }, apart[1]!));
  if (/no hospital account/i.test(f.account) && /physician group/i.test(f.account)) {
    return h('span', { class: 'sub wl-acct', title: f.account }, 'No HAR: billed by the physician group');
  }
  return h('span', { class: 'sub wl-acct' }, f.account || 'No hospital account');
}

/** The encounter: its CSN (opening it in Patient 360), date and setting, then its account. */
function encounterCell(f: Finding): Child {
  return [
    f.csn ? h('a', { class: 'pl-link pl-mono wl-csn', href: p360Link(f.patId, `v:${f.csn}`), target: '_blank', rel: 'noreferrer',
      'data-csn': f.csn, title: 'Open this encounter in Patient 360' }, f.csn) : h('span', { class: 'pl-faint' }, '–'),
    h('span', { class: 'sub' }, [f.date ? fmtDate(f.date) : '', f.setting].filter(Boolean).join(' · ')),
    accountLine(f),
  ];
}

/** The claim the finding's line is on, opening it in Patient 360, and the draft it was accepted onto; "Not on a claim"
 *  when its line isn't on one yet, and a dash for a question or a fix to another record, which touch no claim. */
function claimCell(f: Finding, acts: DemoAction[]): Child {
  const c = claimOf(f, acts);
  if (!c.id && !c.draft) {
    return c.touchesNone
      ? h('span', { class: 'pl-faint', title: 'A question for the physician or a fix to another record: no claim line changes' }, '—')
      : h('span', { class: 'pl-faint' }, 'Not on a claim');
  }
  const draft = c.draft;
  return [
    c.id ? h('a', { class: 'pl-link pl-mono wl-claim', href: p360Link(f.patId, c.id), target: '_blank', rel: 'noreferrer', 'data-claim': c.id,
      title: 'Open this claim in Patient 360' }, c.id) : null,
    draft ? h('span', { class: 'sub' }, h('a', { class: 'pl-link wl-draft', href: p360Link(f.patId, draft.id), target: '_blank', rel: 'noreferrer',
      'data-claim': draft.id, title: 'Open the draft claim in Patient 360' },
    `${draft.id}${draft.version && draft.version !== '1' ? ` v${draft.version}` : ''}, ${draft.status || 'draft'}`)) : null,
  ];
}

const PATH_SENTENCE: Record<string, string> = {
  'ai_reader+rules': 'The AI reader quoted the provider’s own words from the record; the rules engine coded them.',
  rules: 'The rules engine found it in the structured data: the codes, charges, edits, grouping or the payer’s policy.',
  indicator: 'Lab results or vital signs pointed to it. They only start a query to the physician; they never add a code by themselves.',
};

/** How this was found: the path (rules, or the AI reader and the rules), the rules with their versions, the model and
 *  the checks it passed. */
function howFound(f: Finding): HTMLElement | null {
  const fb = f.foundBy;
  if (!fb) return null;
  const lead = fb.text || PATH_SENTENCE[fb.path] || '';
  return h('div', { class: 'wl-how', 'data-path': fb.path || null },
    h('h3', { class: 'wl-d-h' }, 'How this was found'),
    lead ? h('p', null, lead) : null,
    fb.rules.length ? h('p', null, h('span', { class: 'pl-label' }, 'Rules '), fb.rules.map((r, i) => [i ? '; ' : '',
      h('a', { class: 'pl-link', href: libraryLink({ ruleId: r.id }) || r.url, 'data-rule': r.id || null },
        `${r.title || r.id}${r.version ? ` (${r.version})` : ''}`)])) : null,
    fb.checks.length ? h('p', { class: 'pl-faint' }, `It passed ${fb.checks.length} check${fb.checks.length === 1 ? '' : 's'}; the technical details list them.`) : null);
}

/** A coder-review item: the code for each answer to the judgment it depends on. No answer is assumed. */
function reviewChoice(r: { ifHigh: string; ifModerate: string }): HTMLElement {
  return h('ul', { class: 'wl-codes' },
    r.ifHigh ? h('li', null, h('span', { class: 'pl-mono' }, r.ifHigh), ' if the decision making is high') : null,
    r.ifModerate ? h('li', null, h('span', { class: 'pl-mono' }, r.ifModerate), ' if it is moderate') : null,
    h('li', { class: 'pl-faint' }, 'No payment change is claimed until a coder decides.'));
}

/** The query as the physician will read it in In Basket: the engine's text, or its parts. Shown before Approve. */
/** What the message to the physician is: a documentation query, or a request to correct a signed note in an addendum. */
const askWord = (a: DemoAction): string => (/addendum/i.test(`${a.query?.title ?? ''} ${a.epicStep}`) ? 'addendum request' : 'query');

function queryPreview(q: QueryText, word: string): HTMLElement {
  const body: Child = q.text
    ? h('div', { class: 'wl-query-text' }, q.text)
    : [
      q.to ? h('div', null, h('span', { class: 'pl-label' }, 'To '), q.to) : null,
      q.title ? h('div', null, h('span', { class: 'pl-label' }, 'Subject '), q.title) : null,
      q.question ? h('p', null, q.question) : null,
      q.indicators.length ? [h('div', { class: 'pl-label' }, 'From the chart'),
        h('ul', { class: 'wl-q-list' }, q.indicators.map((x) => h('li', null, x.text, x.source ? h('span', { class: 'pl-faint' }, ` · ${x.source}`) : null)))] : null,
      q.options.length ? [h('div', { class: 'pl-label' }, 'The physician chooses'),
        h('ul', { class: 'wl-q-list' }, q.options.map((o) => h('li', null, o)))] : null,
    ];
  return h('details', { class: 'wl-query', open: true }, h('summary', null, `The ${word} as the physician will read it`), h('div', { class: 'wl-query-body' }, body));
}

/** Everything a person needs only to trace it: the engines' ids, the rule keys and versions, the AI reader and the
 *  checks it passed. Closed by default, under the plain story. */
function techDetails(f: Finding, acts: DemoAction[]): HTMLElement {
  const fb = f.foundBy;
  const kv: [string, string][] = [
    ['Finding', f.id],
    ['Reference case', f.tech.caseId],
    ['Patient (PAT_ID)', f.patId],
    ['MRN', f.mrn],
    ['Encounter (CSN)', f.csn],
    ['Hospital account (HAR)', f.har],
    ['Claim', f.tech.claimId],
    ['Episode', f.episodeId],
    ['Record', [f.tech.record, f.tech.module].filter(Boolean).join(' · ')],
    ['Actions', acts.map((a) => `${a.id} (${a.kind || a.epic}, ${a.state})`).join('; ')],
    ['Rules', fb?.rules.map((r) => `${r.id}${r.version ? ` ${r.version}` : ''}`).join('; ') ?? ''],
    ['Found by', fb?.path ?? ''],
    ['AI reader', [fb?.model, fb?.aiStatus && fb.aiStatus.replace(/_/g, ' ')].filter(Boolean).join(' · ')],
    ['Notes searched', f.notesSearched.join(', ')],
    ['Checks passed', fb?.checks.join('; ') ?? ''],
    ['Confidence', f.tech.confidence],
  ];
  return h('details', { class: 'wl-tech' }, h('summary', null, 'Technical details'),
    h('dl', { class: 'pl-kv wl-tech-kv' }, kv.filter(([, v]) => !!v).map(([k, v]) => [h('dt', null, k), h('dd', { class: 'pl-mono' }, v)])));
}

export default defineView({
  id: 'worklist',
  title: 'Worklist',
  plain: true,
  async mount(ctx) {
    const page = ctx.page;
    // A work queue takes the screen's width.
    page.classList.add('wl-wide');
    ctx.cleanup(() => page.classList.remove('wl-wide'));
    page.append(
      h('div', { class: 'pl-eyebrow wl-eyebrow' }, 'Coding command center · the five demo patients ', syn()),
      h('h1', { class: 'pl-h1' }, 'Worklist'),
      h('p', { class: 'pl-lede' },
        'Every code mismatch on the demo patients: where what was coded or filed doesn’t match what the chart supports, and the ',
        'questions a physician must answer first. Critical ones come first. Open a row to read why and what it rests on; the Epic ',
        'action is what fixes it, and the buttons move it along.'));
    const body = h('div', { class: 'wl-body' }, h('p', { class: 'pl-empty' }, 'Loading the findings…'));
    page.append(body);

    const [fr, ar] = await Promise.all([
      ctx.api.demoFindings().catch((e: Error) => e),
      ctx.api.demoActions().catch(() => null),
    ]);
    if (ctx.signal.aborted) return {};
    if (fr instanceof Error) {
      body.replaceChildren(h('p', { class: 'pl-empty' }, `The findings didn’t load: ${fr.message}`));
      return {};
    }
    let findings = rowsOf(fr, 'findings').map(readFinding).filter((f) => f.id);
    let actions = withSavedSteps(rowsOf(ar, 'items', 'actions').map(readAction).filter((a) => a.id));
    const today = wallNow();
    const live = ctx.api.state.mode === 'live';

    let filters = readFilters(ctx.route.query);
    const opened = new Set<string>();
    let focus = ctx.route.query.get('f') ?? '';
    if (focus) opened.add(focus);
    const notes = new Map<string, string>();

    // Filters ------------------------------------------------------------------------------------------------------
    const patientSel = h('select', { class: 'pl-field wl-patient', 'aria-label': 'Patient' });
    // The patients, in the order they first show, with their open counts (Patient 360's two columns); drawn again when
    // the data is read again.
    const fillPatients = (): void => {
      const patients = new Map<string, { name: string; open: number; critical: number }>();
      for (const f of findings) {
        const p = patients.get(f.patId) ?? { name: f.patient || f.patId, open: 0, critical: 0 };
        if (f.isOpen) { p.open++; if (f.critical) p.critical++; }
        patients.set(f.patId, p);
      }
      patientSel.replaceChildren(h('option', { value: '' }, `All ${patients.size} patients`),
        ...[...patients].map(([id, p]) => h('option', { value: id }, `${p.name} · ${p.open} open${p.critical ? `, ${p.critical} critical` : ''}`)));
      patientSel.value = filters.patient;
    };
    fillPatients();
    patientSel.addEventListener('change', () => { filters.patient = patientSel.value; focus = ''; render(); });
    // Urgent (the claim goes out tonight) is its own choice, apart from critical; it shows when something is urgent.
    const showSeg = plainSeg<Show>([{ value: 'all', label: 'All' }, { value: 'critical', label: 'Critical only' },
      ...(findings.some((f) => f.urgency) ? [{ value: 'urgent' as const, label: 'Urgent only' }] : [])],
    filters.show, (v) => { filters.show = v; focus = ''; render(); }, 'Show');
    const statusSeg = plainSeg<StatusFilter>(STATUS_OPTIONS, filters.status, (v) => { filters.status = v; focus = ''; render(); }, 'Status');
    const count = h('div', { class: 'wl-count', 'aria-live': 'polite' });
    const bar = h('div', { class: 'wl-filters' },
      h('label', { class: 'wl-filter' }, h('span', { class: 'pl-label' }, 'Patient'), patientSel),
      h('div', { class: 'wl-filter' }, h('span', { class: 'pl-label' }, 'Show'), showSeg.el),
      h('div', { class: 'wl-filter' }, h('span', { class: 'pl-label' }, 'Status'), statusSeg.el),
      count);

    const tbody = h('tbody');
    const table = h('table', { class: 'pl-tbl wl-tbl' },
      h('colgroup', null, COLS.map((c) => h('col', { class: `c-${c}` }))),
      h('thead', null, h('tr', null,
        h('th', null, 'Encounter'),
        h('th', null, 'Claim'),
        h('th', null, 'What’s wrong'),
        h('th', null, 'Critical'),
        h('th', { class: 'r' }, 'Payment effect'),
        h('th', null, 'Status'),
        h('th', null, 'Who acts'),
        h('th', null, 'Epic action'))),
      tbody);
    const terms = h('div', { class: 'wl-foot' },
      h('p', { class: 'pl-terms' }, 'Payment effect: what the claim would be paid if fixed; + where the bill leaves money out, − where it bills more than the record supports.'),
      termsNote([]));
    // Live, while the server can't answer (a build holds its database), the page shows the copy saved with the app and
    // says so; it gives way to the server's answer when it comes.
    const savedNote = h('p', { class: 'wl-saved', role: 'status' });
    let saved = live && isFixtureAnswer(fr);
    const showSaved = (): void => {
      savedNote.hidden = !saved;
      savedNote.textContent = saved ? `The app server didn’t answer just now, so this is the copy saved with the app. The page asks the server again every ${refreshSeconds()} seconds and updates when it answers.` : '';
    };
    showSaved();
    body.replaceChildren(bar, savedNote, table, terms);

    // Rows --------------------------------------------------------------------------------------------------------
    const rowsNow = (): Row[] => findings.map((f) => {
      const acts = actionsOf(f, actions);
      return { f, acts, main: acts[0], due: deadlineOf(f, acts), stage: stageOf(f, acts[0]) };
    }).sort(byUrgency);

    const visible = (r: Row): boolean => {
      if (filters.patient && r.f.patId !== filters.patient) return false;
      if (filters.show === 'critical' && !r.f.critical) return false;
      if (filters.show === 'urgent' && !r.f.urgency) return false;
      if (filters.status === 'open') return r.f.isOpen;
      if (filters.status !== 'all') return r.stage === filters.status;
      return true;
    };

    const dueLine = (d: { date: string; label: string } | null): Child => {
      if (!d) return null;
      const n = daysUntil(d.date, today);
      return [
        h('span', { class: `sub${n <= 7 ? ' wl-soon' : ''}` }, `Due ${n === 0 ? 'today' : n === 1 ? 'tomorrow' : `${fmtDate(d.date)}, ${inDays(n)}`}`),
        d.label && d.label !== 'Due' ? h('span', { class: 'sub' }, d.label) : null,
      ];
    };

    const verbButtons = (a: DemoAction | undefined, list: { verb: ActionVerb; label: string; primary?: boolean }[], inRow = false): HTMLElement[] => {
      if (!a || ctx.signal.aborted) return [];
      // A query is read before it is approved: in the row its Approve opens the row on the query's text.
      if (inRow && a.query && a.verbs.includes('approve')) {
        const b = h('button', { type: 'button', class: 'pl-btn small ink', 'data-verb': 'preview', 'data-action': a.id },
          askWord(a) === 'query' ? 'Preview the query' : 'Preview the request');
        b.addEventListener('click', (e) => {
          e.stopPropagation();
          const fid = a.findingIds.find((x) => findings.some((f) => f.id === x)) ?? '';
          if (fid && !opened.has(fid)) flip(fid);
          requestAnimationFrame(() => tbody.querySelector<HTMLElement>(`.wl-act[data-action="${CSS.escape(a.id)}"] .wl-query`)?.scrollIntoView({ block: 'nearest' }));
        });
        return [b];
      }
      // After the first of two approvals, Approve is the second approver's (a coding supervisor), unless the claim
      // builder holds the correction: then the supervisor approves the claim in Patient 360.
      const sr = a.secondReview;
      const second = !!sr && !!sr.firstBy && !sr.done;
      return list.filter((v) => a.verbs.includes(v.verb) || (v.verb === 'submit' && a.verbs.includes('send')))
        .filter((v) => !(second && v.verb === 'approve' && sr!.via === 'claim builder'))
        .map((v) => {
          const asSupervisor = second && v.verb === 'approve';
          const label = asSupervisor ? (inRow ? 'Approve as supervisor' : `Approve as ${sr!.role.toLowerCase()}`) : v.label;
          const b = h('button', { type: 'button', class: `pl-btn small${'primary' in v && v.primary ? ' ink' : ''}`, 'data-verb': v.verb, 'data-action': a.id,
            'data-second': asSupervisor ? '1' : null }, label);
          const body = asSupervisor ? { by: `${sr!.role} (Simulated)`, role: sr!.role } : undefined;
          b.addEventListener('click', (e) => { e.stopPropagation(); void act(a, v.verb, b, body); });
          return b;
        });
    };

    const row = (r: Row): HTMLElement[] => {
      const { f, main } = r;
      const isOpen = opened.has(f.id);
      const toggle = h('button', { type: 'button', class: 'wl-sum', 'aria-expanded': String(isOpen), 'aria-controls': `wl-d-${f.id}` },
        h('span', { class: 'wl-caret', 'aria-hidden': 'true' }, isOpen ? '▾' : '▸'), f.summary || f.kind || f.id);
      toggle.addEventListener('click', (e) => { e.stopPropagation(); flip(f.id); });
      const note = notes.get(f.id);
      const tr = h('tr', {
        class: `wl-row${isOpen ? ' on' : ''}${f.critical && f.isOpen ? ' crit' : ''}`, 'data-finding': f.id, 'data-patient': f.patId,
        'data-critical': f.critical ? '1' : '0', 'data-open': f.isOpen ? '1' : '0', 'aria-current': f.id === focus ? 'true' : null,
      },
        h('td', null, encounterCell(f)),
        h('td', null, claimCell(f, r.acts)),
        h('td', null, toggle, h('span', { class: 'sub' }, [f.summary ? f.kind : '', foundLabel(f)].filter(Boolean).join(' · '))),
        h('td', null, f.critical
          ? [h('span', { class: 'wl-crit' }, 'Critical'), f.reasons.map((x, i) => h('span', { class: 'sub wl-reason' },
            // The deadline itself shows under Status; here it is named as the reason it is.
            f.reasonKeys[i] === 'deadline' && r.due ? 'A filing deadline within 7 days.' : x))]
          : h('span', { class: 'pl-faint' }, 'No')),
        h('td', { class: 'r' }, f.review && !f.dollars ? h('span', { class: 'pl-muted' }, 'No payment change claimed')
          : f.dollars == null ? h('span', { class: 'pl-faint', title: 'Not on a claim, or it depends on an answer' }, 'Not priced') : moneyEffect(f.dollars),
          f.paymentNote ? h('span', { class: 'sub' }, f.paymentNote) : null,
          f.recovery.note || f.recovery.dollars ? h('span', { class: 'sub' }, f.recovery.note || `The payer recovers ${fmtNum(f.recovery.dollars ?? 0, 'usd_cents')}`) : null,
          f.atRisk ? h('span', { class: 'sub' }, `${fmtNum(f.atRisk, 'usd_cents')} at risk if the payer reviews`) : null),
        h('td', null, statusText(f, main), dueLine(r.due),
          main?.secondReview?.firstBy && !main.secondReview.done
            ? h('span', { class: 'sub wl-second-sub' }, `A ${main.secondReview.role.toLowerCase()} approves next`) : null,
          f.urgency ? h('span', { class: 'sub wl-urgent', title: f.urgency.text }, h('b', null, 'Urgent. '), f.urgency.label) : null),
        h('td', null, main?.whoActs || f.owner || h('span', { class: 'pl-faint' }, '–')),
        h('td', null,
          h('span', null, main?.epic || f.epic || '–', main ? [' ', syn()] : null),
          main?.epicStep ? h('span', { class: 'sub' }, main.epicStep) : null,
          h('span', { class: 'wl-verbs' }, verbButtons(main, VERBS, true)),
          note ? h('span', { class: 'sub wl-note', role: 'status' }, note) : null));
      tr.addEventListener('click', (e) => {
        if ((e.target as HTMLElement).closest('a, button, select, input')) return;
        flip(f.id);
      });
      if (!isOpen) return [tr];
      return [tr, detail(r)];
    };

    const detail = (r: Row): HTMLElement => {
      const { f, acts } = r;
      const left = h('div', { class: 'wl-d-why' },
        h('h3', { class: 'wl-d-h' }, 'Why'),
        h('p', null, f.why || f.summary),
        f.editMessage ? h('p', null, h('b', null, 'What the edit says: '), f.editMessage) : null,
        f.noteSays ? h('p', null, h('b', null, 'What the signed notes say: '), f.noteSays) : null,
        f.quality ? h('p', null, h('b', null, 'Quality: '), f.quality) : null,
        howFound(f),
        f.urgency ? h('p', { class: 'wl-urgent-p' }, h('b', null, 'Urgent. '), f.urgency.text) : null,
        h('div', { class: 'wl-d-codes' },
          h('div', null, h('h4', { class: 'pl-label' }, 'Coded on the account and claims'),
            f.coded.length || !f.valueCoded ? codeList(f.coded, 'Nothing coded for this') : h('p', { class: 'wl-value' }, f.valueCoded)),
          h('div', null, h('h4', { class: 'pl-label' }, f.review ? 'For a coder to decide' : 'What the record supports'),
            f.review ? reviewChoice(f.review)
              : f.supported.length || !f.valueSupported
                ? codeList(f.supported, f.kindCode === 'missing_documentation' ? 'No code until the physician answers' : 'No code: the record doesn’t support one')
                : h('p', { class: 'wl-value' }, f.valueSupported))));
      const refs = h('div', { class: 'wl-d-refs' },
        h('h3', { class: 'wl-d-h' }, 'References'),
        f.citations.length ? h('ul', { class: 'wl-cites' }, f.citations.map(citeItem)) : h('p', { class: 'pl-faint' }, 'No references recorded.'));
      const actsEl = h('div', { class: 'wl-d-acts' },
        h('h3', { class: 'wl-d-h' }, acts.length > 1 ? 'Actions' : 'Action'),
        acts.length ? acts.map((a) => h('div', { class: 'wl-act', 'data-action': a.id },
          h('div', { class: 'wl-act-head' }, h('b', null, a.title || a.epic), syn()),
          h('div', { class: 'pl-muted' }, [a.epic, a.statusLabel].filter(Boolean).join(' · ')),
          a.epicStep ? h('div', { class: 'pl-faint' }, a.epicStep) : null,
          a.whoActs ? h('div', { class: 'pl-faint' }, `Who acts: ${a.whoActs}`) : null,
          a.secondReview ? h('div', { class: 'wl-second' }, secondReviewLine(a)) : null,
          a.due ? h('div', { class: 'pl-faint' }, `${a.due.label}: ${fmtDate(a.due.date)}, ${inDays(daysUntil(a.due.date, today))}`) : null,
          a.query ? queryPreview(a.query, askWord(a)) : null,
          h('div', { class: 'wl-verbs' }, verbButtons(a, VERBS), verbButtons(a, MORE_VERBS))))
          : h('p', { class: 'pl-faint' }, 'No action drafted yet.'),
        h('a', { class: 'pl-btn wl-p360', href: p360Link(f.patId, f.id), target: '_blank', rel: 'noreferrer', 'data-p360': f.id }, 'Open in Patient 360 ↗'));
      return h('tr', { class: 'wl-detail', id: `wl-d-${f.id}`, 'data-detail': f.id },
        h('td', { colspan: String(COLS.length) }, h('div', { class: 'wl-d' }, left, refs, actsEl), techDetails(f, acts)));
    };

    function flip(id: string): void {
      if (opened.has(id)) opened.delete(id); else opened.add(id);
      render();
    }

    // A patient heads its group: name (opening the Coding tab in Patient 360), MRN and PAT_ID, its open, critical and
    // urgent counts and the net payment effect of fixing them.
    const patientRow = (g: PatientGroup): HTMLElement => h('tr', { class: 'wl-pat', 'data-patient': g.id },
      h('td', { colspan: String(COLS.length) }, h('div', { class: 'wl-pat-in' },
        h('a', { class: 'wl-pat-name', href: p360Link(g.id, ''), target: '_blank', rel: 'noreferrer', title: 'Open the patient’s Coding tab in Patient 360' },
          g.name, ext()),
        h('span', { class: 'wl-ids pl-mono' }, [g.mrn ? `MRN ${g.mrn}` : '', g.id].filter(Boolean).join(' · ')),
        h('span', { class: 'wl-gcounts', 'data-open': String(g.open), 'data-critical': String(g.critical), 'data-urgent': String(g.urgent) },
          h('b', { class: 'pl-num' }, fmtNum(g.open)), ' open · ',
          h('b', { class: `pl-num${g.critical ? ' wl-crit' : ''}` }, fmtNum(g.critical)), ' critical · ',
          h('b', { class: `pl-num${g.urgent ? ' wl-urgent-n' : ''}` }, fmtNum(g.urgent)), ' urgent'),
        h('span', { class: 'wl-gpay' }, h('span', { class: 'pl-label' }, 'Payment effect if fixed '),
          Math.abs(g.net) >= 0.005 ? moneyEffect(g.net) : h('span', { class: 'pl-muted' }, 'none')))));

    // Its episodes under it, indented: name (opening the episode in Patient 360), dates, open and critical counts.
    const episodeRow = (g: PatientGroup, e: EpisodeGroup): HTMLElement => h('tr', { class: 'wl-ep', 'data-patient': g.id, 'data-episode': e.id || null },
      h('td', { colspan: String(COLS.length) }, h('div', { class: 'wl-ep-in' },
        e.id ? h('a', { class: 'wl-ep-name', href: p360Link(g.id, e.id), target: '_blank', rel: 'noreferrer', title: 'Open this episode in Patient 360' },
          e.label || 'Episode', ext()) : h('span', { class: 'wl-ep-name' }, e.label || 'Episode'),
        e.first ? h('span', { class: 'wl-ep-dates' }, spanOf(e.first, e.last, e.ongoing),
          e.next ? ` · ${e.next.charAt(0).toLowerCase()}${e.next.slice(1)}` : '') : null,
        h('span', { class: 'wl-gcounts', 'data-open': String(e.open), 'data-critical': String(e.critical) },
          h('b', { class: 'pl-num' }, fmtNum(e.open)), ' open · ',
          h('b', { class: `pl-num${e.critical ? ' wl-crit' : ''}` }, fmtNum(e.critical)), ' critical'))));

    function render(): void {
      const rows = rowsNow();
      const shown = rows.filter((r) => visible(r) || r.f.id === focus);
      const out: HTMLElement[] = [];
      for (const g of groupsOf(rows, shown)) {
        if (out.length) out.push(h('tr', { class: 'wl-gap', 'aria-hidden': 'true' }, h('td', { colspan: String(COLS.length) })));
        out.push(patientRow(g));
        for (const e of g.episodes) out.push(episodeRow(g, e), ...e.rows.flatMap(row));
      }
      tbody.replaceChildren(...(out.length
        ? out
        : [h('tr', null, h('td', { colspan: String(COLS.length), class: 'pl-empty' }, 'Nothing matches these filters.'))]));
      // Each coding term is underlined the first time it shows, with its meaning in the note under the table.
      terms.lastElementChild?.replaceWith(termsNote(glossTerms(table)));
      const crit = shown.filter((r) => r.f.critical).length;
      const urgent = shown.filter((r) => r.f.urgency).length;
      const up = shown.reduce((s, r) => s + Math.max(0, r.f.dollars ?? 0), 0);
      const down = shown.reduce((s, r) => s + Math.min(0, r.f.dollars ?? 0), 0);
      const word = filters.status === 'open' ? 'code mismatches' : 'findings';
      count.replaceChildren();
      append(count,
        h('b', { class: 'pl-num' }, fmtNum(shown.length)), ` ${shown.length === 1 ? word.replace(/es$|s$/, '') : word}`,
        ' · ', h('b', { class: 'pl-num' }, fmtNum(crit)), ' critical',
        urgent ? [' · ', h('b', { class: 'pl-num' }, fmtNum(urgent)), ' urgent'] : null,
        up || down ? [' · payment effect ', up ? moneyEffect(up) : null, up && down ? ' and ' : null, down ? moneyEffect(down) : null] : null);
      // The address keeps the filters and the finding in focus, so a link or a reload opens the same queue.
      const q = new URLSearchParams();
      if (filters.patient) q.set('patient', filters.patient);
      if (filters.show === 'critical') q.set('critical', '1');
      if (filters.show === 'urgent') q.set('urgent', '1');
      if (filters.status !== 'open') q.set('status', filters.status);
      if (focus) q.set('f', focus);
      const want = `#/worklist${q.size ? `?${q}` : ''}`;
      if (location.hash !== want) history.replaceState(null, '', want);
    }

    async function act(a: DemoAction, verb: ActionVerb, btn: HTMLButtonElement, body?: { by: string; role: string }): Promise<void> {
      btn.disabled = true;
      const fid = a.findingIds[0] ?? '';
      notes.delete(fid);
      try {
        const res = await ctx.api.actDemo(a.id, verb, body);
        const next = res && typeof res.action === 'object' && res.action ? readAction(res.action as Record<string, unknown>) : null;
        if (next) actions = actions.map((x) => (x.id === a.id ? next : x));
        else if (!res) {
          // No server (fixture mode, the published snapshot): the step happens here, and the snapshot keeps it.
          const moved = simulate(a, verb, body);
          actions = actions.map((x) => (x.id === a.id ? moved : x));
          saveStep(a.id, stepOf(moved));
        }
        else await refresh();
      } catch (err) {
        // The server's refusal in its own words, without the API path some of them name.
        notes.set(fid, (err as Error).message.replace(/\s*\((?:GET|POST|PUT|DELETE) \/api\/[^)]*\)/g, ''));
      }
      if (!ctx.signal.aborted) render();
    }

    async function refresh(): Promise<void> {
      if (!live) return;
      const next = await ctx.api.demoActions().catch(() => null);
      if (next && !ctx.signal.aborted) actions = rowsOf(next, 'items', 'actions').map(readAction).filter((a) => a.id);
    }

    // Live, the page reads the findings and their actions again, every few seconds and soon after a stream event for these
    // patients (the stream carries the whole system's), and draws again only when something moved. A busy server's
    // answer (the saved copy) never replaces data the server gave.
    const fsig = (list: Finding[]) => JSON.stringify(list.map((f) =>
      [f.id, f.isOpen, f.critical, f.status, f.statusLabel, f.dollars, f.urgency?.label ?? '', f.claimLink?.id ?? '', f.summary, f.why]));
    const asig = (list: DemoAction[]) => list.map((a) =>
      `${a.id}:${a.state}:${a.statusLabel}:${a.verbs.join('')}:${a.secondReview?.firstBy ?? ''}:${a.secondReview?.done ?? ''}`).join('|');
    keepLive(ctx, async () => {
      const [f2, a2] = await Promise.all([ctx.api.demoFindings().catch(() => null), ctx.api.demoActions().catch(() => null)]);
      if (!f2 || ctx.signal.aborted) return;
      const copy = isFixtureAnswer(f2);
      if (copy && !saved) return;
      const nf = rowsOf(f2, 'findings').map(readFinding).filter((f) => f.id);
      const na = a2 && (!isFixtureAnswer(a2) || copy) ? rowsOf(a2, 'items', 'actions').map(readAction).filter((a) => a.id) : actions;
      const moved = fsig(nf) !== fsig(findings) || asig(na) !== asig(actions);
      if (copy !== saved) { saved = copy; showSaved(); }
      if (!moved) return;
      findings = nf;
      actions = na;
      fillPatients();
      render();
    }, (name, msg) => (name === 'action'
      ? actions.some((a) => a.id === msg.action_id)
      : findings.some((f) => f.id === msg.finding_id || (msg.csn != null && f.csn === String(msg.csn)))));

    render();
    // A finding opened by its link scrolls up under the table's header (it stays on top), unless it shows already.
    const reveal = () => {
      if (!focus) return;
      const tr = tbody.querySelector<HTMLElement>(`tr[data-finding="${CSS.escape(focus)}"]`);
      const scroller = page.parentElement;
      if (!tr || !scroller) return;
      const head = table.tHead?.getBoundingClientRect().height ?? 0;
      const box = scroller.getBoundingClientRect(), r = tr.getBoundingClientRect();
      if (r.top >= box.top + head && r.bottom <= box.bottom - 40) return;
      // Its patient's head comes into view with it when both fit.
      let pat: Element | null = tr.previousElementSibling;
      while (pat && !pat.classList.contains('wl-pat')) pat = pat.previousElementSibling;
      const t = pat?.getBoundingClientRect();
      const anchor = t && r.bottom - t.top <= box.height - head - 40 ? t : r;
      scroller.scrollTop += anchor.top - box.top - head - 6;
    };
    requestAnimationFrame(reveal);

    return {
      update(route: Route) {
        filters = readFilters(route.query, filters);
        patientSel.value = filters.patient;
        showSeg.set(filters.show);
        statusSeg.set(filters.status);
        focus = route.query.get('f') ?? '';
        if (focus) opened.add(focus);
        render();
        requestAnimationFrame(reveal);
      },
    };
  },
});

/** Without a server, an action moves on here: approve, then send; a retry sends again. */
/** The second review in words: what it takes before the first approval, who acts next after it, and who approved. */
function secondReviewLine(a: DemoAction): string {
  const sr = a.secondReview!;
  const role = sr.role.toLowerCase();
  if (sr.done) return `Approved twice: ${sr.firstBy || 'first'}, then a ${role}. ${sr.reason}`;
  if (!sr.firstBy) return `Takes two approvals. ${sr.reason} After the first, a ${role} who isn’t the first approver approves it.`;
  if (sr.via === 'claim builder') {
    return a.nextStep || `${sr.reason} ${sr.firstBy} accepted it on draft claim ${sr.claimId || 'in the claim builder'}; the ${role} approves that claim in Patient 360’s claim builder.`;
  }
  return a.nextStep || `Waits for a ${role}’s approval. ${sr.reason} ${sr.firstBy} approved it first.`;
}

/** Fixture mode: the server's steps, without the server. A correction that raises payment waits after one approval. */
function simulate(a: DemoAction, verb: ActionVerb, body?: { by: string; role: string }): DemoAction {
  const sr = a.secondReview;
  if (verb === 'approve' && sr && !sr.done) {
    if (!sr.firstBy) {
      const by = 'Coding command center';
      return { ...a, statusLabel: 'Needs second review', waitingOn: 'second_review', secondReview: { ...sr, firstBy: by },
        nextStep: `Waits for a ${sr.role.toLowerCase()}’s approval: ${sr.reason} ${by} approved it first.` };
    }
    if (!body?.role) return a;
    return { ...simulate({ ...a, secondReview: null }, 'approve'), secondReview: { ...sr, done: true }, waitingOn: '', nextStep: '' };
  }
  if (verb === 'approve') return { ...a, state: 'approved', verbs: ['submit', 'withdraw'], statusLabel: 'Approved, ready to send', whoActs: a.whoActs };
  if (verb === 'submit' || verb === 'retry') {
    // Who has it next: the physician for an In Basket message, the payer for a claim, else Epic.
    const next = /in basket/i.test(a.epic) || a.target === 'epic:inbasket' ? 'The physician'
      : a.target.startsWith('clearinghouse') || /clearinghouse/i.test(a.epic) ? 'The payer, through the clearinghouse' : 'Epic';
    return { ...a, state: 'submitted', verbs: [], statusLabel: sentLabel(a), whoActs: next };
  }
  if (verb === 'withdraw') return { ...a, state: 'withdrawn', verbs: [], statusLabel: 'Withdrawn', whoActs: '' };
  if (verb === 'reverse') return { ...a, state: 'reversed', verbs: [], statusLabel: 'Reversed', whoActs: '' };
  return a;
}
