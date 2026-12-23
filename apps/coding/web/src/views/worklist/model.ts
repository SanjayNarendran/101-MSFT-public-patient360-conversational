// The demo patients' findings (E1's engine output, the rows Patient 360's Coding tab shows: p360_coding_finding) and their
// actions (E2), read into one shape for the Worklist and the Overview. Counts follow Patient 360's rule exactly: a code
// mismatch is a finding with is_open; a critical one also has critical. The readers accept the engines' field names and
// a few near variants, so a renamed field shows as a gap rather than breaking the page.

import type { ViewContext } from '../types';
import { savedSteps, type SavedStep } from '../../snapshot';

export interface Code { code: string; name: string; poa?: string }
export interface Citation {
  kind: string;
  label: string;
  ref: string;
  /** The published source (a guideline PDF, a payer bulletin), opened outside. */
  url: string;
  /** Where the evidence opens, when the engine gives a link. */
  href: string;
  quote: string;
  /** A result (lab, vital), with its time. */
  value: string;
  time: string;
  detail: string;
  ruleId: string;
  version: string;
  versionId: string;
}

/** How a finding was found and what it rests on (E1's found_by). */
export interface FoundBy {
  /** rules: structured data, edits, grouping or a payer policy; ai_reader+rules: the AI reader quoted the provider and the
   *  rules engine coded it; indicator: labs or vital signs that only start a query. */
  path: string;
  model: string;
  rules: { id: string; version: string; title: string; url: string }[];
  checks: string[];
  /** The engine's own sentence, when it writes one. */
  text: string;
  /** Whether the AI reader corroborated a recording check: off, not_read, stale, not_found or corroborated. */
  aiStatus: string;
}

export interface Finding {
  id: string;
  patId: string;
  patient: string;
  mrn: string;
  episodeId: string;
  episode: string;
  /** The episode's own span (Clarity EPISODE START_DATE and END_DATE, as Patient 360 shows it), when the row says. */
  episodeStart: string;
  episodeEnd: string;
  /** An open episode's next visit, in words ("Postpartum visit planned 20 Jan 2027"). */
  episodeNext: string;
  /** The row carries E1's claim fields (claim_id on every finding, claim_link), so an empty claim means none. */
  claimKnown: boolean;
  har: string;
  /** Where the finding is billed, in plain words ("Billed by the physician group on a professional claim; no hospital
   *  account" for a physician-office visit, which has no HAR). */
  account: string;
  csn: string;
  date: string;
  setting: string;
  kind: string;
  /** The engine's kind (documented_not_coded, record_mismatch…), for grouping. */
  kindCode: string;
  summary: string;
  why: string;
  critical: boolean;
  reasons: string[];
  /** The engine's token for each reason (payment, unsupported, quality, deadline, missed_hcc), when it gives them. */
  reasonKeys: string[];
  /** Open or in progress: counted as a code mismatch, as Patient 360 counts it. */
  isOpen: boolean;
  coded: Code[];
  supported: Code[];
  /** The claim payment change if fixed: + the bill leaves money out, − the bill has money the record doesn't support. */
  dollars: number | null;
  /** Dollars that depend on the finding if a payer reviews the claim (no change today). */
  atRisk: number | null;
  paymentNote: string;
  quality: string;
  deadline: { date: string; label: string } | null;
  /** The engine's sentence on why the deadline matters, when it gives one. */
  deadlineText: string;
  /** Why it should be done soon though it isn't critical (the claim goes out tonight), apart from critical: the engine's
   *  sentence and its short label. */
  urgency: { text: string; label: string; date: string; claim: string } | null;
  /** A coder decides between two answers (a visit level that depends on a judgment): the code for each. */
  review: { ifHigh: string; ifModerate: string } | null;
  /** For a record that isn't a code (an OB history, a worksheet box): what it says and what the chart supports. */
  valueCoded: string;
  valueSupported: string;
  /** What the payer would take back or pay once corrected, when the engine says. */
  recovery: { dollars: number | null; note: string };
  /** The claim edit's own message, for an edit failure ("Included in 29881; not separately payable"). */
  editMessage: string;
  /** A recording check: what the signed notes say instead, and the notes it searched (their ids). */
  noteSays: string;
  notesSearched: string[];
  /** Accepted onto a claim the command center drafted (E2's claim_link): the draft, its version and its status. */
  claimLink: { id: string; version: string; status: string } | null;
  citations: Citation[];
  status: string;
  statusLabel: string;
  owner: string;
  epic: string;
  actionIds: string[];
  p360: string;
  foundBy: FoundBy | null;
  /** For the technical details: the engines' own ids and labels. */
  tech: { caseId: string; claimId: string; record: string; confidence: string; module: string };
}

export interface SecondReview { reason: string; role: string; firstBy: string; done: boolean; via: string; claimId: string }

/** A documentation query as the physician reads it in In Basket. */
export interface QueryText {
  text: string;
  title: string;
  to: string;
  question: string;
  indicators: { text: string; source: string }[];
  options: string[];
}

export interface DemoAction {
  id: string;
  kind: string;
  state: string;
  title: string;
  summary: string;
  epic: string;
  epicStep: string;
  whoActs: string;
  statusLabel: string;
  verbs: string[];
  due: { date: string; label: string } | null;
  findingIds: string[];
  patId: string;
  csn: string;
  approverRole: string;
  /** The claim the action works on (its payload's claim_id, or the original of a replacement claim). */
  claimId: string;
  /** The system it goes to: epic:coding, clearinghouse:837I, epic:inbasket… */
  target: string;
  dollars: number | null;
  p360: string;
  simulated: boolean;
  query: QueryText | null;
  /** A correction that raises the expected payment takes two approvers (E2's second review): why, the second
   *  approver's role, who approved first (empty until someone has), whether both have, and where the second happens
   *  when the first was saved in Patient 360's claim builder. */
  secondReview: SecondReview | null;
  /** What the action waits on ("second_review") and the server's sentence for the next step. */
  waitingOn: string;
  nextStep: string;
  raw: Record<string, unknown>;
}

type R = Record<string, unknown>;
const obj = (v: unknown): R => (v && typeof v === 'object' && !Array.isArray(v) ? (v as R) : {});
const str = (...vs: unknown[]): string => {
  for (const v of vs) if (v != null && v !== '' && typeof v !== 'object') return String(v);
  return '';
};
const num = (...vs: unknown[]): number | null => {
  for (const v of vs) if (v != null && v !== '' && typeof v !== 'object' && Number.isFinite(Number(v))) return Number(v);
  return null;
};
/** A list, a JSON text of a list, or one value. */
const arr = (v: unknown): unknown[] => {
  if (Array.isArray(v)) return v;
  if (typeof v === 'string' && v.trim().startsWith('[')) {
    try { const p = JSON.parse(v) as unknown; return Array.isArray(p) ? p : [p]; } catch { return [v]; }
  }
  return v == null || v === '' ? [] : [v];
};
const truthy = (v: unknown) => v === true || v === 1 || v === 'true' || v === '1';
/** Ids: a list, a JSON list or a comma-separated text. */
const ids = (v: unknown): string[] => arr(v).flatMap((x) => String(x).split(',')).map((x) => x.trim()).filter(Boolean);

/** The kind of encounter in plain words (the export writes codes). */
const SETTING: Record<string, string> = {
  inpatient: 'Inpatient stay', observation: 'Emergency, kept for observation', emergency: 'Emergency visit',
  surgery: 'Outpatient surgery', outpatient_surgery: 'Outpatient surgery', clinic: 'Clinic visit', delivery: 'Delivery stay',
  obstetric_inpatient: 'Delivery stay', newborn: 'Newborn stay', births: 'Birth stay', prenatal: 'Prenatal visit',
  postpartum: 'Postpartum visit', preop: 'Pre-op visit', pre_op: 'Pre-op visit',
};
const settingWords = (...vs: unknown[]): string => {
  for (const v of vs) {
    const t = str(v);
    if (t) return SETTING[t] ?? (/^[a-z_]+$/.test(t) ? t.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) : t);
  }
  return '';
};

/** The rows of a list answer: an array, or { findings | items | rows: [...] }. */
export function rowsOf(v: unknown, ...keys: string[]): R[] {
  if (Array.isArray(v)) return v.map(obj);
  const o = obj(v);
  for (const k of [...keys, 'items', 'rows', 'data']) if (Array.isArray(o[k])) return (o[k] as unknown[]).map(obj);
  return [];
}

function codes(v: unknown): Code[] {
  return arr(v).map((c) => {
    if (typeof c === 'string') return { code: c, name: '' };
    const o = obj(c);
    return { code: str(o.code, o.id), name: str(o.name, o.label, o.description, o.plain), poa: str(o.poa) || undefined };
  }).filter((c) => c.code);
}

/** Codes as the export writes them: code_coded with code_coded_name and poa_coded, one code or parallel lists. */
function flatCodes(code: unknown, name: unknown, poa: unknown): Code[] {
  const cs = arr(code), ns = arr(name), ps = arr(poa);
  return cs.map((c, i) => ({ code: str(c), name: str(ns[i]), poa: str(ps[i]) || undefined })).filter((c) => c.code);
}

function dueOf(v: unknown): { date: string; label: string } | null {
  if (!v) return null;
  if (typeof v === 'string') {
    if (v.trim().startsWith('{')) { try { return dueOf(JSON.parse(v)); } catch { return null; } }
    return { date: v.slice(0, 10), label: '' };
  }
  const o = obj(v);
  const date = str(o.date, o.due_date, o.on).slice(0, 10);
  return date ? { date, label: str(o.label, o.what, o.text) } : null;
}

function citation(v: unknown): Citation {
  const o = obj(v);
  const ruleId = str(o.rule_id, o.rule);
  return {
    kind: str(o.kind, o.type) || 'other',
    label: str(o.label, o.rule_title, o.title, o.name),
    // A rule's reference is its section; evidence keeps its own reference (note:…, lab:…@…) out of sight.
    ref: ruleId ? str(o.section) : '',
    url: str(o.url, o.source_url),
    href: ruleId ? '' : str(o.href, o.link),
    quote: str(o.quote, o.excerpt),
    value: str(o.value),
    time: str(o.time).slice(0, 16),
    detail: str(o.detail),
    ruleId,
    version: str(o.rule_version, o.version_label, o.version),
    versionId: str(o.version_id),
  };
}

function foundBy(v: unknown): FoundBy | null {
  if (v == null || v === '') return null;
  if (typeof v === 'string' && !v.trim().startsWith('{')) return { path: '', model: '', rules: [], checks: [], text: v, aiStatus: '' };
  let o = obj(v);
  if (typeof v === 'string') { try { o = obj(JSON.parse(v)); } catch { return null; } }
  const m = o.model;
  const mo = obj(m);
  const prompt = str(o.prompt_version, mo.prompt_version, mo.prompt);
  return {
    path: str(o.path, o.kind),
    model: [typeof m === 'string' ? m : str(mo.name, mo.model, mo.id), prompt && `prompt ${prompt}`].filter(Boolean).join(', '),
    rules: arr(o.rules).map((x) => {
      if (typeof x === 'string') return { id: x, version: '', title: '', url: '' };
      const r = obj(x);
      return { id: str(r.rule_id, r.id), version: str(r.version, r.rule_version), title: str(r.title, r.registry_title, r.name), url: str(r.url, r.source_url) };
    }).filter((r) => r.id || r.title),
    checks: arr(o.checks).map((x) => (typeof x === 'string' ? x : str(obj(x).label, obj(x).text, obj(x).check))).filter(Boolean),
    text: plainProse(str(o.text, o.plain, o.summary, o.sentence)),
    aiStatus: str(obj(o.ai_reader).status),
  };
}

/** The command center's page for a rule or a code set version (Rules and sources). */
export function libraryLink(o: { ruleId?: string; versionId?: string }): string {
  if (o.ruleId) return `#/library?rule=${encodeURIComponent(o.ruleId)}`;
  if (o.versionId) return `#/library?version=${encodeURIComponent(o.versionId)}`;
  return '';
}

export const PATH_LABEL: Record<string, string> = {
  rules: 'Rules engine',
  'ai_reader+rules': 'AI reader and rules engine',
  indicator: 'Labs or vital signs, to start a query',
  transcript: 'From the visit recording',
};

/** How a finding was found, in a few words. A query whose indicators come from the visit recording, with no lab result,
 *  vital sign or medicine behind it, says so; one with both names both. Codes never come from the recording: it only
 *  starts the question. */
export function foundLabel(f: Finding): string {
  const p = f.foundBy?.path ?? '';
  if (/transcript|recording|ambient/i.test(p)) return PATH_LABEL.transcript!;
  if (p === 'indicator' || f.kindCode === 'missing_documentation') {
    const kinds = new Set(f.citations.map((c) => c.kind));
    const heard = kinds.has('transcript') || kinds.has('transcript_turn');
    const measured = ['lab', 'vital', 'med', 'medication'].some((k) => kinds.has(k));
    if (heard && !measured) return PATH_LABEL.transcript!;
    if (heard) return 'Labs and the visit recording, to start a query';
  }
  return PATH_LABEL[p] ?? p;
}

/** Rule keys the engines write into their sentences, "(GL-PROVIDER-DOCUMENTATION)", belong in the technical details:
 *  the plain story keeps the rule's name. Code-set names (ICD-10-CM, MS-DRG) stay. */
const KEEP = new Set(['ICD-10-CM', 'ICD-10-PCS', 'MS-DRG', 'E/M', 'CMS-HCC']);
const KEY = /^[A-Z][A-Z0-9_-]*$/;
const YEAR = /^(?:FY)?\d{4}$/;
export function plainProse(t: string): string {
  // "(GL-PROVIDER-DOCUMENTATION)", "(EM-MDM-ED, CPT2026)" or "(NCCI-CH4-E6, 2026)": parentheses holding only keys and
  // years, one of them a rule key. The Technical details keep them.
  return t.replace(/\s*\(([A-Z0-9][A-Z0-9_ ,-]*)\)/g, (m, inner: string) => {
    const items = inner.split(/\s*,\s*/);
    const ruleKey = (k: string) => KEY.test(k) && /[-_]/.test(k) && !KEEP.has(k);
    return items.some(ruleKey) && items.every((k) => KEY.test(k) || YEAR.test(k)) ? '' : m;
  }).replace(/\s+([.,;:])/g, '$1');
}

export function readFinding(r: R): Finding {
  const pat = obj(r.patient), enc = obj(r.encounter), ep = obj(r.episode);
  const pay = obj(r.payment ?? (typeof r.payment_effect === 'object' ? r.payment_effect : null));
  const q = r.quality_effect ?? r.quality;
  const qo = obj(q);
  const epic = r.epic_action;
  const status = str(r.status) || 'open';
  const from = str(r.from_drg), to = str(r.to_drg);
  const drgMove = from && to ? (from === to ? `DRG ${from} holds` : `DRG ${from} to ${to}`) : '';
  const coded = r.code_coded !== undefined ? flatCodes(r.code_coded, r.code_coded_name, r.poa_coded) : codes(r.coded ?? r.codes_coded);
  const supported = r.code_supported !== undefined ? flatCodes(r.code_supported, r.code_supported_name, r.poa_supported)
    : codes(r.supported ?? r.record_supports ?? r.codes_supported);
  return {
    id: str(r.finding_id, r.id),
    patId: str(r.pat_id, pat.pat_id, pat.id),
    patient: str(r.patient_name, pat.name, typeof r.patient === 'string' ? r.patient : ''),
    mrn: str(r.mrn, pat.mrn),
    episodeId: str(r.episode_id, ep.id, ep.episode_id),
    episode: str(r.episode_label, r.episode_name, r.episode_title, ep.label, ep.name),
    episodeStart: str(r.episode_start, ep.start_date, ep.start).slice(0, 10),
    episodeEnd: str(r.episode_end, ep.end_date, ep.end).slice(0, 10),
    episodeNext: str(r.episode_next_visit, ep.next_visit),
    claimKnown: 'claim_link' in r,
    har: str(r.har, r.hsp_account_id, obj(r.account).har),
    account: str(r.account_label),
    csn: str(r.pat_enc_csn_id, r.csn, enc.csn),
    date: str(r.encounter_date, enc.date, enc.admit_date, r.date).slice(0, 10),
    setting: str(r.setting_label, enc.setting_label) || settingWords(r.encounter_kind, r.setting, enc.setting),
    kind: str(r.kind_label, r.kind),
    kindCode: str(r.kind),
    summary: plainProse(str(r.summary, r.title)),
    why: plainProse(str(r.why, r.explanation)),
    critical: truthy(r.critical),
    reasons: arr(r.critical_reasons_text ?? r.critical_reasons ?? r.reasons)
      .map((x) => (typeof x === 'string' ? x : str(obj(x).label, obj(x).text, obj(x).reason))).filter(Boolean),
    reasonKeys: r.critical_reasons_text != null ? arr(r.critical_reasons).map(String) : [],
    isOpen: r.is_open != null ? truthy(r.is_open) : status === 'open' || status === 'in_progress',
    coded,
    supported,
    dollars: num(typeof r.payment_effect !== 'object' ? r.payment_effect : null, pay.dollars, pay.amount, r.payment_dollars, r.dollars_delta,
      typeof r.payment === 'number' ? r.payment : null),
    atRisk: num(r.at_risk, r.dollars_at_risk),
    paymentNote: str(r.payment_note, pay.note, pay.label, pay.text) || drgMove,
    quality: typeof q === 'string' ? q : str(qo.effect, qo.label, qo.text, qo.measure),
    deadline: (() => {
      const d = dueOf(r.deadline ?? r.due);
      return d ? { date: d.date, label: str(r.deadline_label) || d.label } : null;
    })(),
    urgency: (() => {
      let u: unknown = r.urgency;
      if (typeof u === 'string' && u.trim().startsWith('{')) { try { u = JSON.parse(u); } catch { /* a sentence */ } }
      if (u == null || u === '' || u === false) return null;
      const o = obj(u);
      const text = typeof u === 'string' ? u : str(o.text, o.reason, o.label);
      const label = str(r.urgency_label, o.label) || text;
      return text ? { text, label, date: str(o.date, o.due).slice(0, 10), claim: str(o.claim_id, r.claim_id) } : null;
    })(),
    review: (() => {
      let v: unknown = r.review_json ?? r.review ?? obj(r.detail).review;
      if (typeof v === 'string') { try { v = JSON.parse(v); } catch { v = null; } }
      const o = obj(v);
      const ifHigh = str(o.if_high), ifModerate = str(o.if_moderate);
      return ifHigh || ifModerate ? { ifHigh, ifModerate } : null;
    })(),
    valueCoded: str(r.value_coded),
    valueSupported: str(r.value_supported),
    // Live: {amount, paid_rate, text}; the export: the amount, with recovery_note beside it.
    recovery: { dollars: num(r.recovery, obj(r.recovery).amount), note: str(r.recovery_note, obj(r.recovery).text) },
    editMessage: str(r.edit_message),
    noteSays: str(r.note_says),
    notesSearched: ids(r.notes_searched),
    claimLink: (() => {
      let v: unknown = r.claim_link;
      if (typeof v === 'string') { try { v = JSON.parse(v); } catch { v = null; } }
      const o = obj(v);
      if (str(o.claim_id)) return { id: str(o.claim_id), version: str(o.version), status: str(o.claim_status, o.status) || 'draft' };
      // Until the row carries the link itself, the engine's status says it: "Accepted, on draft claim C1-837I-01 v2".
      const m = /on (draft )?claim ([A-Za-z0-9][A-Za-z0-9-]*)(?: v(\d+))?(?: \(([^)]+)\))?/.exec(str(r.status_label));
      return m && str(r.status) === 'accepted' ? { id: m[2]!, version: m[3] ?? '', status: m[1] ? 'draft' : m[4] ?? '' } : null;
    })(),
    deadlineText: (() => {
      const tokens = arr(r.critical_reasons).map(String), texts = arr(r.critical_reasons_text).map(String);
      const i = tokens.indexOf('deadline');
      return i >= 0 && tokens.length === texts.length ? texts[i] ?? '' : '';
    })(),
    citations: arr(r.citations).map(citation).filter((c) => c.label || c.ref || c.quote),
    status,
    statusLabel: str(r.status_label),
    owner: str(r.owner_role, r.who_acts, r.owner),
    epic: typeof epic === 'string' ? epic : str(obj(epic).label, obj(epic).kind),
    actionIds: ids(r.action_ids ?? r.action_id),
    p360: str(r.p360_url, r.p360_link),
    foundBy: foundBy(r.found_by),
    tech: { caseId: str(r.case_finding_id), claimId: str(r.claim_id), record: str(r.record), confidence: str(r.confidence), module: str(r.module) },
  };
}

function queryOf(r: R): QueryText | null {
  const payload = obj(r.payload);
  const q = obj(payload.query ?? r.query);
  const text = str(r.query_text, q.text);
  if (!text && !q.question) return null;
  const to = q.to;
  return {
    text,
    title: str(q.title),
    to: typeof to === 'string' ? to : str(obj(to).name),
    question: str(q.question),
    indicators: arr(q.indicators).map((x) => (typeof x === 'string' ? { text: x, source: '' } : { text: str(obj(x).text), source: str(obj(x).source) })).filter((x) => x.text),
    options: arr(q.options).map(String).filter(Boolean),
  };
}

export function readAction(r: R): DemoAction {
  return {
    id: str(r.action_id, r.id),
    kind: str(r.kind),
    state: str(r.state),
    title: str(r.title, r.summary),
    summary: str(r.summary),
    epic: str(r.epic_action),
    epicStep: str(r.epic_step),
    whoActs: str(r.who_acts),
    statusLabel: str(r.status_label),
    verbs: arr(r.verbs).map(String),
    due: dueOf(r.due),
    findingIds: [...new Set([...ids(r.finding_ids), ...(r.finding_id ? [String(r.finding_id)] : [])])],
    patId: str(r.pat_id),
    csn: str(r.csn),
    approverRole: str(r.approver_role),
    claimId: str(obj(r.payload).claim_id, obj(r.payload).original_claim_id),
    target: str(r.target_system, r.target),
    dollars: num(r.dollars),
    p360: str(r.p360_url),
    simulated: truthy(r.simulated) || truthy(obj(r.payload).simulated) || arr(r.tags).map(String).includes('Simulated'),
    query: queryOf(r),
    secondReview: (() => {
      const s = obj(r.second_review);
      if (!r.second_review || s.required === false) return null;
      const first = obj(s.first_approval);
      return { reason: str(s.reason), role: str(s.role) || 'Coding supervisor', firstBy: str(first.by), done: truthy(s.done),
        via: str(first.via, s.via), claimId: str(first.claim_id, s.claim_id) };
    })(),
    waitingOn: str(r.waiting_on),
    nextStep: str(r.next_step),
    raw: r,
  };
}

/** Where a finding stands, for the status filter: waiting here, moving along elsewhere, or settled. */
export type Stage = 'todo' | 'underway' | 'done';

const STAGE: Record<string, Stage> = {
  drafted: 'todo', rejected: 'todo', open: 'todo', new: 'todo',
  approved: 'underway', submitted: 'underway', retrying: 'underway', signature: 'underway', in_progress: 'underway', waiting: 'underway',
  acknowledged: 'done', done: 'done', resolved: 'done', withdrawn: 'done', reversed: 'done', dismissed: 'done',
};

export const STAGE_LABEL: Record<Stage, string> = { todo: 'To do', underway: 'Under way', done: 'Done' };

/** The actions on a finding: the ones still in someone's hands first; among those, the one that resolves the finding
 *  (the finding's own Epic action) before a hold on the bill. */
export function actionsOf(f: Finding, actions: DemoAction[]): DemoAction[] {
  const order = (a: DemoAction) => ({ todo: 0, underway: 1, done: 2 }[STAGE[a.state] ?? 'underway']);
  const fit = (a: DemoAction) => (a.epic && a.epic === f.epic ? 0 : a.kind === 'claim_hold' || /hold/i.test(a.epic) ? 2 : 1);
  return actions.filter((a) => a.findingIds.includes(f.id) || f.actionIds.includes(a.id))
    .sort((a, b) => order(a) - order(b) || fit(a) - fit(b));
}

export function stageOf(f: Finding, a: DemoAction | undefined): Stage {
  if (!f.isOpen) return 'done';
  if (a) return STAGE[a.state] ?? 'underway';
  return STAGE[f.status] ?? 'todo';
}

export function statusText(f: Finding, a: DemoAction | undefined): string {
  if (a?.statusLabel) return a.statusLabel;
  if (a?.state) return a.state[0]!.toUpperCase() + a.state.slice(1);
  if (f.statusLabel) return f.statusLabel;
  return { todo: 'Open', underway: 'Under way', done: 'Resolved' }[stageOf(f, undefined)];
}

/** The next deadline on a finding: its own, or one of its actions' (which names what is due). */
export function deadlineOf(f: Finding, acts: DemoAction[]): { date: string; label: string } | null {
  const all = [f.deadline, ...acts.map((a) => a.due)].filter((d): d is { date: string; label: string } => !!d?.date);
  const first = all.sort((x, y) => x.date.localeCompare(y.date) || Number(!x.label) - Number(!y.label))[0];
  return first ? { date: first.date, label: first.label || 'Due' } : null;
}

/** Open before settled, critical first, then urgent, then the soonest deadline, then the biggest payment effect. */
export function byUrgency(a: { f: Finding; due: { date: string } | null }, b: { f: Finding; due: { date: string } | null }): number {
  if (a.f.isOpen !== b.f.isOpen) return a.f.isOpen ? -1 : 1;
  if (a.f.critical !== b.f.critical) return a.f.critical ? -1 : 1;
  if (!!a.f.urgency !== !!b.f.urgency) return a.f.urgency ? -1 : 1;
  const da = a.due?.date ?? '9999', db = b.due?.date ?? '9999';
  if (da !== db) return da.localeCompare(db);
  return Math.abs(b.f.dollars ?? 0) - Math.abs(a.f.dollars ?? 0);
}

/** Whole days from today to a date (negative: past). */
export function daysUntil(date: string, today: Date): number {
  const d = new Date(`${date.slice(0, 10)}T00:00:00`);
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((d.getTime() - t.getTime()) / 86400000);
}

export function inDays(n: number): string {
  if (n === 0) return 'today';
  if (n === 1) return 'tomorrow';
  if (n === -1) return 'yesterday';
  return n > 0 ? `in ${n} days` : `${-n} days ago`;
}

/** The fields a step in the browser changes on an action (the published snapshot keeps them per browser). */
export function stepOf(a: DemoAction): SavedStep {
  return { state: a.state, verbs: a.verbs, statusLabel: a.statusLabel, whoActs: a.whoActs, waitingOn: a.waitingOn,
    nextStep: a.nextStep, secondReview: a.secondReview };
}

/** The snapshot's actions with this browser's steps on them. */
export function withSavedSteps(actions: DemoAction[]): DemoAction[] {
  const saved = savedSteps();
  return actions.map((a) => (saved[a.id] ? { ...a, ...(saved[a.id] as Partial<DemoAction>) } : a));
}

/** Where a sent action went, in words, marked simulated: the snapshot has no Epic or clearinghouse behind it. */
export function sentLabel(a: DemoAction): string {
  const t = a.target.toLowerCase();
  const addendum = /addendum/i.test(`${a.query?.title ?? ''} ${a.epicStep}`);
  if (t.startsWith('clearinghouse') || /clearinghouse/i.test(a.epic)) return 'Sent to the clearinghouse (simulated)';
  if (t === 'epic:inbasket' || /in basket/i.test(a.epic)) {
    return addendum ? 'Addendum request sent to the physician’s In Basket (simulated)' : 'Query sent to the physician’s In Basket (simulated)';
  }
  if (t === 'epic:coding' || /coding work queue/i.test(a.epic)) return 'Sent to Epic’s coding work queue (simulated)';
  if (t === 'epic:claims' || /bill hold/i.test(a.epic)) return 'Hold placed on the claim in Epic (simulated)';
  if (t === 'epic:problem_list' || /problem list/i.test(a.epic)) return 'Sent to the problem list in Epic (simulated)';
  if (t.startsWith('ncdave') || /birth certificate/i.test(a.epic)) return 'Sent to the birth certificate worksheet in NCDAVE (simulated)';
  return `Sent to ${a.epic || 'Epic'} (simulated)`;
}

/** Where Patient 360 runs: ?p360=<base> wins, then the build's (VITE_P360_BASE: Patient 360's Fabric URL in the
 *  published snapshot), else Patient 360 on this computer. */
export function p360Base(): string {
  const q = new URLSearchParams(location.search).get('p360');
  return (q || String(import.meta.env.VITE_P360_BASE ?? '') || 'http://127.0.0.1:5178').replace(/\/$/, '');
}

/** Patient 360's Coding tab, opened on a finding (or an episode). ?p360=<base> moves every link to another Patient 360. */
/** How often a live page reads the demo data again, in seconds: ?refresh=<seconds> (1 or more), else 15. */
export function refreshSeconds(): number {
  const n = Number(new URLSearchParams(location.search).get('refresh'));
  return Number.isFinite(n) && n >= 1 ? n : 15;
}

/** A live page stays current: `again` reads the demo data once more (and draws only if it changed), every few seconds
 *  and soon after a stream event that touches these patients. Fixture mode has nothing to read again. */
export function keepLive(ctx: ViewContext, again: () => Promise<void>,
  relevant: (name: 'finding' | 'action', msg: Record<string, unknown>) => boolean): void {
  if (ctx.api.state.mode !== 'live') return;
  let busy = false;
  let pending = 0;
  const run = () => {
    if (busy || ctx.signal.aborted) return;
    busy = true;
    void again().catch(() => undefined).finally(() => { busy = false; });
  };
  const timer = window.setInterval(run, refreshSeconds() * 1000);
  const soon = () => { clearTimeout(pending); pending = window.setTimeout(run, 300); };
  ctx.on('finding', (msg) => { if (relevant('finding', obj(msg))) soon(); });
  ctx.on('action', (msg) => { if (relevant('action', obj(msg))) soon(); });
  ctx.cleanup(() => { clearInterval(timer); clearTimeout(pending); });
}

/** The demo episodes' own dates from E1's export for Patient 360 (p360_coding_episode, written by build_fixtures.py), for
 *  as long as /api/findings doesn't carry episode_start and episode_end. */
type EpisodeRow = { episode_id: string; start_date: string | null; end_date: string | null; next_visit?: string | null };
const episodesSnapshot = import.meta.glob<{ episodes: EpisodeRow[] }>('../../fixtures/episodes.*.json', { import: 'default', eager: true });
const EPISODE_SPANS = new Map((episodesSnapshot['../../fixtures/episodes.demo.json']?.episodes ?? [])
  .map((e) => [String(e.episode_id), { start: e.start_date ?? '', end: e.end_date ?? '', next: e.next_visit ?? '' }]));

/** The episode's own span: the row's dates, else the export's; empty when neither has them (the encounters' dates
 *  stand in then). A start with no end is an open episode (a pregnancy through postpartum care), with its next visit. */
export function episodeSpan(f: Finding): { start: string; end: string; ongoing: boolean; next: string } {
  if (f.episodeStart) return { start: f.episodeStart, end: f.episodeEnd, ongoing: !f.episodeEnd, next: f.episodeNext };
  const s = EPISODE_SPANS.get(f.episodeId);
  return s?.start ? { start: s.start, end: s.end, ongoing: !s.end, next: s.next } : { start: '', end: '', ongoing: false, next: '' };
}

/** Records that are no claim: a fix there touches no claim line (a problem list, a quality record, a birth certificate). */
const CLAIM_RECORDS = new Set(['facility_claim', 'pro_claim', 'hospital_claim', 'claim']);

/** The claim a finding's line is on: its own claim id, else the claim its urgency or its actions name; the draft it was
 *  accepted onto; and, with neither, whether it touches no claim at all (a question, or a fix to another record). */
export function claimOf(f: Finding, acts: DemoAction[]): { id: string; draft: Finding['claimLink']; touchesNone: boolean } {
  // E1's rows name the claim on every finding; before they did, the urgency or the actions named a hospital claim.
  const id = f.tech.claimId || (f.claimKnown ? '' : f.urgency?.claim || acts.map((a) => a.claimId).find(Boolean) || '');
  const touchesNone = !id && (f.kindCode === 'missing_documentation' || (!!f.tech.record && !CLAIM_RECORDS.has(f.tech.record)));
  return { id, draft: f.claimLink, touchesNone };
}

export function p360Link(patId: string, e: string): string {
  return `${p360Base()}/p/${encodeURIComponent(patId)}?tab=coding${e ? `&e=${encodeURIComponent(e)}` : ''}`;
}
