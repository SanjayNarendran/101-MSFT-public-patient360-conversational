/**
 * Claim work on the Coding tab, kept apart from the drawing so it can be tested: the coding command center's claims
 * (port 8774, Epic simulated) merged over the exported ones, a claim's lines with the encounter line each came from,
 * what a selection of lines does to a claim, and the wording for it. The command center's API is in DEMO.md, "Claim
 * work"; every claim and figure is Simulated.
 */
import type { CodingAccount, CodingBundle, CodingClaim, CodingCode, CodingFinding } from '@/components/patient/coding/types';
import { isAccepted, isOpen, lineClaims, lineId, onClaim } from '@/lib/codingView';

export { statusWord } from '@/lib/codingView';

/** One line of a claim: a diagnosis (seq 1 the principal or first-listed), a procedure, or a service line. */
export interface ClaimLine {
  code_row_id: string | null;
  /** dx | px | service */
  kind: string;
  seq: number | null;
  code: string;
  label: string | null;
  /** Y, N, U, W or 1, on an 837I's diagnoses. */
  poa?: string | null;
  modifiers?: string[] | string | null;
  units?: number | null;
  charge?: number | null;
  dos?: string | null;
  /** A service line's diagnosis pointers (diagnosis seqs), and their codes. */
  pointers?: number[] | null;
  pointer_codes?: string[] | null;
  revenue_code?: string | null;
  /** Where the service was given (CMS place of service code: 11 office, 21 inpatient, 22 outpatient, 23 ED). */
  place_of_service?: string | null;
  /** Anesthesia time on an anesthesia line, in minutes; the claim bills it as minutes (SV1 MJ). */
  minutes?: number | null;
  /** On a draft made in the command center: what it does to the claim it updates or replaces. */
  change?: 'added' | 'removed' | 'changed' | null;
  note?: string | null;
  finding_id?: string | null;
}

/** A change a draft makes, in plain words, with the issue or line it came from. */
export interface ClaimChange {
  text: string;
  kind?: string | null;
  finding_id?: string | null;
  code_row_id?: string | null;
}

/** A claim as the command center lists it (GET /api/claims). */
export interface ApiClaim {
  claim_id: string;
  version?: number | null;
  /** 837I or 837P */
  kind?: string | null;
  /** UB-04 or CMS-1500 */
  form?: string | null;
  csn?: string | null;
  har?: string | null;
  pat_id?: string | null;
  payer?: string | null;
  /** drafted | pending | draft or needs_second_review (made here) | submitted | accepted | rejected | paid | denied | discarded */
  status: string;
  status_label?: string | null;
  sent?: boolean | null;
  frequency?: string | null;
  frequency_label?: string | null;
  original_claim_id?: string | null;
  replaced_by?: string | null;
  payer_claim_number?: string | null;
  created_here?: boolean | null;
  statement_from?: string | null;
  statement_to?: string | null;
  billed?: number | null;
  payment?: { expected?: number | null; paid?: number | null; basis?: string | null } | null;
  lines?: ClaimLine[];
  changes?: ClaimChange[];
  /** saved, approved, submitted, 999, 277CA, 835; the 835 with what was allowed and paid, and the net after a recovery. */
  history?: { ts: string | null; event: string; text?: string | null; by?: string | null; paid?: number | null; allowed?: number | null; net?: number | null }[];
  documents?: { html?: string | null; x12?: string | null } | null;
  /** False while a facility claim has no itemized charges: its form says Incomplete and it can't be submitted. */
  complete?: boolean | null;
  actions?: string[];
  /** The edits run on a claim made here; submitting is refused while one fails. */
  edits?: ClaimEdit[];
}

/** Issue and line numbers in their order: 2.1.9 before 2.1.14. */
export function byNumber(a: string | null | undefined, b: string | null | undefined): number {
  const pa = (a ?? '').split('.');
  const pb = (b ?? '').split('.');
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] ?? '';
    const y = pb[i] ?? '';
    const d = (parseInt(x, 10) || 0) - (parseInt(y, 10) || 0) || x.localeCompare(y);
    if (d) return d;
  }
  return 0;
}

/** The code a claim line shows: its HCPCS or CPT code, else the revenue code it is billed under ("rev 0120"). */
export const lineCode = (l: Pick<ClaimLine, 'code' | 'revenue_code'>) => l.code || (l.revenue_code ? `rev ${l.revenue_code}` : '');

/** A claim's service lines span more than one day (an inpatient stay, a global obstetric package): each shows its date. */
export const spansDays = (lines: Pick<ClaimLine, 'kind' | 'dos'>[]) => new Set(lines.filter((l) => l.kind === 'service' && l.dos).map((l) => l.dos)).size > 1;

/** A claim edit the command center ran (NCCI, MUE, valid on the date of service, POA, sequencing), with the registry
 * version of each rule in force on the date of service. */
export interface ClaimEdit {
  name: string;
  /** True only when the edit passed, false when it failed, null when it was partial, not checked or doesn't apply. */
  passed: boolean | null;
  status?: 'passed' | 'failed' | 'partial' | 'not_checked' | 'not_applicable' | null;
  /** The codes the edit checked, and those it has no table for. */
  checked?: string[] | null;
  not_checked?: string[] | null;
  /** The issues the edit is about (the sequencing edit names the findings it checked). */
  finding_ids?: string[] | null;
  ran?: boolean | null;
  note?: string | null;
  rule_id?: string | null;
  rules?: { rule_id: string; version?: string | null; version_id?: string | null; citation?: string | null; title?: string | null; kind?: string | null }[];
}

/** An edit's result in words. Codes an edit has no table for are never shown as passed. */
export function editResult(e: ClaimEdit): { cls: 'ok' | 'bad' | 'part' | 'skip'; label: string } {
  switch (e.status) {
    case 'passed':
      return { cls: 'ok', label: 'Passed' };
    case 'failed':
      return { cls: 'bad', label: 'Failed' };
    case 'partial':
      return { cls: 'part', label: 'Not fully checked' };
    case 'not_checked':
      return { cls: 'skip', label: 'Not checked' };
    case 'not_applicable':
      return { cls: 'skip', label: "Doesn't apply" };
  }
  if (e.ran === false) return { cls: 'skip', label: 'Not run' };
  if (e.passed === true) return { cls: 'ok', label: 'Passed' };
  if (e.passed === false) return { cls: 'bad', label: 'Failed' };
  return { cls: 'skip', label: 'Not checked' };
}

/** What adding codes or accepting changes would do to a claim (POST /api/claims/preview), before anything is saved. */
export interface ClaimPreview {
  /** update, replacement or new; a rejected claim corrected and sent again has a mode of its own. */
  mode: 'update' | 'replacement' | 'new' | (string & {});
  mode_label?: string | null;
  /** What the mode means: a replacement, a rejected claim's resubmission or an appeal. */
  mode_help?: string | null;
  target?: {
    claim_id: string;
    status: string;
    status_label?: string | null;
    form?: string | null;
    kind?: string | null;
    frequency?: string | null;
    original_claim_id?: string | null;
    payer_claim_number?: string | null;
  } | null;
  claim?: {
    claim_id: string;
    version?: number | null;
    form?: string | null;
    kind?: string | null;
    frequency?: string | null;
    original_claim_id?: string | null;
    original_payer_claim_number?: string | null;
  } | null;
  lines_before: ClaimLine[];
  lines_after: ClaimLine[];
  changes: ClaimChange[];
  payment?: { before: number | null; after: number | null; delta: number | null; basis?: string | null; findings_effect?: number | null; agrees?: boolean | null } | null;
  edits: ClaimEdit[];
  blocked: { code_row_id?: string | null; finding_id?: string | null; code?: string | null; reason: string }[];
  /** False when nothing in the selection changes the claim; reason says why in a sentence. */
  ok?: boolean;
  reason?: string | null;
  /** Corrections that have to travel with the selection. They are applied, and listed in changes too. */
  pulled_in?: { finding_id: string; for?: string | null; text: string }[] | null;
  /** A change that raises the expected payment needs a second review before it can be submitted. */
  second_review?: { required: boolean; role?: string | null; reason?: string | null } | null;
  document?: { html?: string | null; x12?: string | null; complete?: boolean | null } | null;
  /** Timing rules from the registry, with their source; never invented. */
  timing?: { text?: string | null; rule_id?: string | null; source?: string | null }[];
}

export interface ClaimRequest {
  pat_id: string;
  csn: string;
  record: 'hospital' | 'professional';
  add: string[];
  apply: string[];
  claim_id?: string | null;
}

export interface SaveResult {
  claim: ApiClaim;
  mode: string;
  accepted?: { finding_id: string; action_id?: string | null; status_label?: string | null }[];
  blocked?: ClaimPreview['blocked'];
}

/** A claim as section 3 draws it: the export's, with what the command center knows about it. */
export type ClaimX = CodingClaim & {
  version?: number | null;
  lines?: ClaimLine[];
  created_here?: boolean | null;
  changes?: ClaimChange[];
  replaced_by?: string | null;
  status_label?: string | null;
  documents?: { html?: string | null; x12?: string | null } | null;
  complete?: boolean | null;
  /** The command center lists it. */
  live?: boolean;
};

const SENT = new Set(['submitted', 'accepted', 'paid', 'rejected', 'denied']);
const UNSENT = new Set(['drafted', 'pending', 'draft', 'held', 'needs_second_review']);

/** A draft that raises the expected payment waits for a second review before it can be submitted. */
export const needsReview = (cl: Pick<ClaimX, 'status'>) => cl.status.toLowerCase() === 'needs_second_review';

/** Gone out to the payer: submitted, accepted, paid, rejected or denied. */
export const isSent = (status: string | null | undefined) => SENT.has((status ?? '').toLowerCase());

/** A draft made in the command center, which can still be submitted or discarded. */
export const isDraftHere = (cl: Pick<ClaimX, 'status' | 'created_here'>) => !!cl.created_here && UNSENT.has(cl.status.toLowerCase());

const isInstitutional = (cl: Pick<ApiClaim, 'kind' | 'form'>) => /837I|UB-?04/i.test(`${cl.kind ?? ''} ${cl.form ?? ''}`);

/** Who answered at each step of a claim made here: the clearinghouse's 999, the payer's 277CA and 835. */
const SOURCE: Record<string, string> = { '999': 'Clearinghouse 999', '277CA': 'Payer 277CA', '835': 'Payer 835' };
const EVENT: Record<string, string> = {
  saved: 'Draft saved',
  pulled_in: 'Comes with the selection',
  review: 'Needs second review',
  approved: 'Second review approved',
  discarded: 'Draft discarded',
  submitted: '837 submitted',
  '999': '999 accepted',
  '277CA': '277CA accepted',
  '835': '835 paid',
};

/** The 835 a claim made here was paid with, as a remittance for the receipt. */
function liveRemits(l: ApiClaim): CodingClaim['remittances'] {
  const r = (l.history ?? []).find((h) => h.event === '835' && (h.paid !== null && h.paid !== undefined));
  if (!r) return [];
  return [
    {
      remit_id: `${l.claim_id}-835`,
      payer_claim_number: l.payer_claim_number ?? null,
      paid_on: r.ts,
      charged: l.billed ?? null,
      allowed: r.allowed ?? null,
      paid: r.paid ?? null,
      patient_responsibility: null,
      adjustments: r.text ?? null,
      remarks: null,
      denial_category: null,
      note: null,
    },
  ];
}

/** The command center's history in the export's shape; the dates of its steps for the progress tracker. */
function liveHistory(l: ApiClaim): Pick<ClaimX, 'history' | 'submitted' | 'accepted' | 'paid_on'> {
  const history = (l.history ?? []).map((h) => {
    const label = h.event === 'saved' && /^draft updated/i.test(h.text ?? '') ? 'Draft updated' : (EVENT[h.event] ?? h.event);
    return {
      ts: h.ts,
      event: /rejected|denied/i.test(h.text ?? '') ? `${h.event} ${/denied/i.test(h.text ?? '') ? 'denied' : 'rejected'}` : label,
      source: SOURCE[h.event] ?? h.by ?? 'Coding command center',
      note: eventNote(label, h.text ?? null),
    };
  });
  const at = (re: RegExp) => history.find((h) => re.test(h.event))?.ts ?? null;
  return {
    history,
    submitted: isSent(l.status) ? at(/submit/i) : null,
    accepted: /accepted|paid|denied/i.test(l.status) ? at(/277CA accepted/i) : null,
    paid_on: /paid/i.test(l.status) ? at(/835 paid/i) : null,
  };
}

/** An event's text without the words its label already says ("Needs second review: It raises …" reads "It raises …");
 * nothing when all that is left is who did it, which the history names as the source. */
function eventNote(label: string, text: string | null): string | null {
  if (!text || !text.toLowerCase().startsWith(label.toLowerCase())) return text;
  const rest = text.slice(label.length).replace(/^[:\s]+/, '');
  if (!rest || /^by\b/i.test(rest)) return null;
  return rest.charAt(0).toUpperCase() + rest.slice(1);
}

/** A finding id in the command center's text, as the issue number the page shows: "(issue 2.1.26)". */
export function plainIds(text: string, numbers?: Map<string, string>): string {
  const no = (id: string) => numbers?.get(id);
  return text
    .replace(/\s*\((f-[\w-]+)\)/g, (_, id: string) => (no(id) ? ` (issue ${no(id)})` : ''))
    .replace(/\bf-\d+-[\w-]+/g, (id) => (no(id) ? `issue ${no(id)}` : 'the issue'));
}

/** The live fields over an exported claim (its dates and payments stay unless the command center has newer ones). */
function overlay(cl: CodingClaim, l: ApiClaim): ClaimX {
  const h = liveHistory(l);
  return {
    ...cl,
    status: l.status || cl.status,
    status_label: l.status_label ?? null,
    version: l.version ?? null,
    lines: l.lines ?? [],
    created_here: l.created_here ?? false,
    changes: l.changes ?? [],
    replaced_by: l.replaced_by ?? null,
    documents: l.documents ?? null,
    complete: l.complete ?? null,
    frequency: l.frequency ?? cl.frequency,
    original_claim_id: l.original_claim_id ?? cl.original_claim_id,
    payer_claim_id: cl.payer_claim_id ?? l.payer_claim_number ?? null,
    // A claim updated here takes the command center's history, which carries the saves and what followed.
    history: l.created_here || !cl.history?.length ? h.history : cl.history,
    submitted: cl.submitted ?? h.submitted,
    accepted: cl.accepted ?? h.accepted,
    paid_on: cl.paid_on ?? h.paid_on,
    remittances: cl.remittances?.length ? cl.remittances : liveRemits(l),
    paid_amount: cl.paid_amount ?? l.payment?.paid ?? null,
    live: true,
  };
}

/** A claim made in the command center, in the export's shape. */
function fromLive(l: ApiClaim, a: CodingAccount): ClaimX {
  return {
    claim_id: l.claim_id,
    form: isInstitutional(l) ? '837I' : '837P',
    status: l.status,
    billed_on: null,
    total: l.billed ?? null,
    frequency: l.frequency ?? null,
    original_claim_id: l.original_claim_id ?? null,
    payer: l.payer ?? a.payer,
    csn: l.csn ?? a.csns[0] ?? null,
    har: l.har ?? a.har,
    from: l.statement_from ?? null,
    to: l.statement_to ?? null,
    type_of_bill: null,
    note: 'Simulated claim, made in the coding command center',
    payer_claim_id: l.payer_claim_number ?? null,
    expected_supported: l.payment?.expected ?? null,
    paid_amount: l.payment?.paid ?? null,
    status_label: l.status_label ?? null,
    version: l.version ?? null,
    lines: l.lines ?? [],
    created_here: l.created_here ?? true,
    changes: l.changes ?? [],
    replaced_by: l.replaced_by ?? null,
    documents: l.documents ?? null,
    complete: l.complete ?? null,
    remittances: liveRemits(l),
    live: true,
    ...liveHistory(l),
  };
}

/** A finding's state in the command center (GET /api/findings?scope=demo): accepted onto a draft claim, or open again. */
export interface LiveFinding {
  finding_id: string;
  status: string;
  status_label?: string | null;
  is_open?: boolean | null;
}

/** The findings with the command center's status over the exported one, so an issue accepted onto a draft says so. */
export function mergeLiveFindings(c: CodingBundle, live: Map<string, LiveFinding> | null | undefined): CodingBundle {
  if (!live?.size) return c;
  let changed = false;
  const findings = c.findings.map((f) => {
    const l = live.get(f.finding_id);
    if (!l || (l.status === f.status && (l.status_label ?? f.status_label) === f.status_label)) return f;
    changed = true;
    return { ...f, status: l.status, status_label: l.status_label ?? f.status_label, is_open: l.is_open ?? l.status === 'open' };
  });
  return changed ? { ...c, findings } : c;
}

/**
 * The bundle with the command center's claims merged over the exported ones: each claim it lists takes its status,
 * version and lines; a claim made there (a draft, a replacement) joins the account of the claim it replaces, or the
 * encounter's account of its kind. Discarded drafts are left out. With no live claims the bundle is returned as is.
 */
export function mergeLiveClaims(c: CodingBundle, live: ApiClaim[] | null | undefined): CodingBundle {
  if (!live?.length) return c;
  const byId = new Map(live.filter((l) => l.status !== 'discarded').map((l) => [l.claim_id, l]));
  const used = new Set<string>();
  const accounts = c.accounts.map((a) => ({
    ...a,
    claims: a.claims.map((cl) => {
      const l = byId.get(cl.claim_id);
      if (!l) return cl;
      used.add(cl.claim_id);
      return overlay(cl, l);
    }),
  }));
  for (const l of byId.values()) {
    if (used.has(l.claim_id)) continue;
    const kind = isInstitutional(l) ? 'hospital' : 'professional';
    const a =
      accounts.find((x) => !!l.original_claim_id && x.claims.some((cl) => cl.claim_id === l.original_claim_id)) ??
      accounts.find((x) => x.kind === kind && (kind === 'hospital' ? !!l.har && x.har === l.har : !!l.csn && x.csns.includes(l.csn)));
    if (a) a.claims = [...a.claims, fromLive(l, a)];
  }
  return { ...c, accounts };
}

/** Every claim of the bundle, by id. */
export function claimsById(c: CodingBundle): Map<string, ClaimX> {
  return new Map(c.accounts.flatMap((a) => a.claims as ClaimX[]).map((cl) => [cl.claim_id, cl]));
}

/** What drafts made here do to each encounter line: the draft and the line's change on it, by the line's id. */
export function draftLines(c: CodingBundle): Map<string, { claim: ClaimX; line: ClaimLine }> {
  const out = new Map<string, { claim: ClaimX; line: ClaimLine }>();
  for (const cl of claimsById(c).values()) {
    if (!cl.created_here || cl.status === 'discarded') continue;
    for (const line of cl.lines ?? []) if (line.code_row_id && line.change) out.set(line.code_row_id, { claim: cl, line });
  }
  return out;
}

/** The issues drafts made here accepted, with the draft. */
export function acceptedOn(c: CodingBundle): Map<string, ClaimX> {
  const out = new Map<string, ClaimX>();
  for (const cl of claimsById(c).values()) {
    if (!cl.created_here || cl.status === 'discarded') continue;
    for (const ch of cl.changes ?? []) if (ch.finding_id) out.set(ch.finding_id, cl);
    for (const line of cl.lines ?? []) if (line.finding_id && line.change) out.set(line.finding_id, cl);
  }
  return out;
}

/** "Diagnosis 1 (principal)", "Procedure 2", "Line 3": a claim line's place, as the export's claim_ref says it. */
export function claimLineRef(line: Pick<ClaimLine, 'kind' | 'seq'>, inpatient = true): string {
  const n = line.seq ?? 0;
  if (line.kind === 'dx') return n === 1 ? `Diagnosis 1 (${inpatient ? 'principal' : 'first-listed'})` : `Diagnosis ${n}`;
  if (line.kind === 'px') return `Procedure ${n}`;
  return `Line ${n}`;
}

/**
 * A claim's lines: the command center's when it lists them, otherwise the export's codes on the claim (diagnoses in
 * claim order, then procedures, then service lines).
 */
export function claimLines(c: CodingBundle, cl: ClaimX): ClaimLine[] {
  if (cl.lines?.length) {
    const record = cl.form === '837I' ? 'hospital' : 'professional';
    return cl.lines.map((l) => (l.code_row_id || l.kind !== 'dx' || !cl.csn ? l : { ...l, code_row_id: `k-${cl.csn}-${record}-${l.code.replace(/\./g, '')}` }));
  }
  const on = c.codes.filter((x) => onClaim(x) && lineClaims(x).includes(cl.claim_id));
  const seqOf = (x: CodingCode) => Number(/\d+/.exec(x.claim_ref ?? '')?.[0] ?? (x.role === 'principal' ? 0 : (x.line ?? 999)));
  const kindOf = (x: CodingCode) => (x.family === 'icd10cm' ? 'dx' : x.family === 'icd10pcs' ? 'px' : 'service');
  const order = { dx: 0, px: 1, service: 2 } as Record<string, number>;
  const rows = on.sort((a, z) => order[kindOf(a)] - order[kindOf(z)] || seqOf(a) - seqOf(z) || (a.line ?? 999) - (z.line ?? 999));
  const n = { dx: 0, px: 0, service: 0 } as Record<string, number>;
  const seen = new Set<string>();
  const out: ClaimLine[] = [];
  for (const x of rows) {
    const k = kindOf(x);
    // A diagnosis printed once on a professional claim, however many lines point to it.
    const id = lineId(x);
    if (seen.has(id)) continue;
    seen.add(id);
    n[k] += 1;
    out.push({
      code_row_id: id,
      kind: k,
      seq: Number(/\d+/.exec(x.claim_ref ?? '')?.[0] ?? n[k]),
      code: x.code,
      label: x.label,
      poa: x.record === 'hospital' && k === 'dx' ? x.poa : null,
      modifiers: x.modifiers,
      units: x.units,
      dos: x.date,
      pointer_codes: k === 'service' ? (x.dx ?? null) : null,
      finding_id: x.finding_id,
    });
  }
  return out;
}

/** A line's selection: a code to add, or its issues to accept, on the hospital account or a physician's claim. */
export interface LinePick {
  /** The line's id. */
  key: string;
  /** The encounter it is on. */
  csn: string;
  /** Its number, "2.1.7". */
  n: string;
  record: 'hospital' | 'professional';
  /** The claim it is on or would join, when known. */
  claimId: string | null;
  /** The code row to add, for a code that isn't on a claim. */
  add: string | null;
  /** The issues to accept, for a line whose issue changes the claim, and what accepting them does (add, remove …). */
  apply: string[];
  kind?: string | null;
  /** Why it can't go on a claim now (the checkbox is disabled); null when it can. */
  blocked: string | null;
}

/** Changes the claim: an issue whose acceptance adds, removes, replaces, resequences or re-flags a code. */
export const changesClaim = (kind: string | null | undefined) => !!kind && kind !== 'none';

/**
 * What a checkbox on a line selects, or null for a line that takes none: a line whose issues change the claim
 * (accept them), or a line that isn't on a claim and that the export says whether it can go on (add it). Disabled,
 * with the reason, when it can't go on now.
 */
export function linePick(codes: CodingCode[], under: CodingFinding[], n: string, parts: CodingFinding[] = []): LinePick | null {
  const x = codes[0];
  if (!x) return null;
  // Issues already accepted onto a draft (the line's own, or one it is part of): the line waits on that claim, and its
  // checkbox says so.
  const accepted = [...under, ...parts].filter(isAccepted);
  under = under.filter(isOpen);
  if (accepted.length && !under.length) {
    return { key: lineId(x), csn: x.csn ?? '', n, record: x.record, claimId: lineClaims(x)[0] ?? null, add: null, apply: [], blocked: accepted[0].status_label ?? 'Accepted onto a draft claim' };
  }
  const kind = codes.map((y) => y.change_kind).find(changesClaim) ?? null;
  const blockedBy = (y: CodingCode) => (y.can_add === false ? (y.can_add_reason ?? "It can't go on a claim yet") : null);
  const base = { key: lineId(x), csn: x.csn ?? '', n, record: x.record, claimId: lineClaims(x)[0] ?? null };
  if (under.length && kind) return { ...base, add: null, apply: under.map((f) => f.finding_id), kind, blocked: blockedBy(x) };
  if (!onClaim(x) && x.can_add !== null && x.can_add !== undefined) return { ...base, add: lineId(x), apply: [], blocked: blockedBy(x) };
  return null;
}

/** The wording for what a selection does to its claim: add to (or update) a claim not sent yet, replace a sent one, or create one. */
export function pickWording(picks: Pick<LinePick, 'add' | 'apply' | 'kind'>[], cl: Pick<ClaimX, 'claim_id' | 'status'> | null): { mode: 'update' | 'replacement' | 'new'; label: string } {
  if (!cl) return { mode: 'new', label: 'Create a claim' };
  const status = cl.status.toLowerCase();
  if (isSent(status)) return { mode: 'replacement', label: `Create a replacement for ${cl.claim_id} (${status})` };
  // Codes that aren't on the claim, or issues whose acceptance adds their code.
  const adds = picks.every((p) => (!!p.add && !p.apply.length) || p.kind === 'add');
  return { mode: 'update', label: `${adds ? 'Add to claim' : 'Update claim'} ${cl.claim_id} (not sent yet)` };
}

/** What one line's button does, in a few words: "Adds it to claim C1-837I-01 (not sent yet)", "Creates a replacement for C3-837P-01 (paid)". */
export function pickEffect(picks: Pick<LinePick, 'add' | 'apply' | 'kind'>[], cl: Pick<ClaimX, 'claim_id' | 'status'> | null): string {
  const w = pickWording(picks, cl);
  if (!cl || w.mode === 'new') return 'Creates a claim';
  if (w.mode === 'replacement') return `Creates a replacement for ${cl.claim_id} (${cl.status.toLowerCase()})`;
  return `${w.label.startsWith('Add') ? 'Adds it to' : 'Updates'} claim ${cl.claim_id} (not sent yet)`;
}

/**
 * The claim a selection on one record goes to: the claim the lines are on, or for the hospital account its latest
 * facility claim, or the encounter's only physician claim; a claim that has been replaced gives way to its replacement.
 * Null when there is none, so a new claim is made.
 */
export function targetClaim(c: CodingBundle, csn: string, record: 'hospital' | 'professional', claimId: string | null): ClaimX | null {
  const claims = c.accounts
    .filter((a) => a.kind === record && (a.csns.includes(csn) || a.claims.some((cl) => cl.csn === csn)))
    .flatMap((a) => a.claims as ClaimX[])
    .filter((cl) => (record === 'hospital') === (cl.form === '837I') && cl.status !== 'discarded');
  const next = (cl: ClaimX) => claims.find((x) => x.claim_id !== cl.claim_id && (x.claim_id === cl.replaced_by || x.original_claim_id === cl.claim_id));
  const latest = (cl: ClaimX, seen = 0): ClaimX => {
    const n = next(cl);
    return n && seen < 5 ? latest(n, seen + 1) : cl;
  };
  const named = claimId ? claims.find((x) => x.claim_id === claimId) : undefined;
  if (named) return latest(named);
  const heads = claims.filter((cl) => !next(cl));
  if (record === 'hospital') return heads[heads.length - 1] ?? null;
  return heads.length === 1 ? heads[0] : null;
}

/**
 * The builder's heading for a preview: what saving it does. An update says whether it only adds codes (`adds`, from
 * the selection) or changes them; otherwise the command center's wording comes first.
 */
export function builderTitle(p: Pick<ClaimPreview, 'mode' | 'mode_label' | 'target' | 'claim'>, adds?: boolean): string {
  const target = p.target?.claim_id;
  if (p.mode === 'update' && adds !== undefined && (target || p.claim?.claim_id)) return `${adds ? 'Add to claim' : 'Update claim'} ${target ?? p.claim?.claim_id} (not sent yet)`;
  if (p.mode_label) return p.mode_label;
  if (p.mode === 'replacement') return `Create a replacement for ${target ?? 'the claim'}${p.target?.status ? ` (${p.target.status.toLowerCase()})` : ''}`;
  if (p.mode === 'update') return `Update claim ${target ?? p.claim?.claim_id ?? 'the claim'} (not sent yet)`;
  return 'Create a claim';
}

/** One plain line under the heading: the draft it makes, and for a replacement, the claim and payer claim number it replaces. */
export function builderNote(p: Pick<ClaimPreview, 'mode' | 'target' | 'claim'>): string {
  const id = p.claim?.claim_id ?? p.target?.claim_id ?? 'a new claim';
  const v = p.claim?.version && p.claim.version > 1 ? `, version ${p.claim.version}` : '';
  if (p.mode === 'replacement') {
    const payer = p.claim?.original_payer_claim_number ?? p.target?.payer_claim_number;
    return `Saves draft ${id}${v}, which replaces ${p.target?.claim_id ?? 'the claim'}${payer ? ` (payer claim ${payer})` : ''}. The original stays as it is until the payer takes the replacement.`;
  }
  if (p.mode === 'update') return `Saves the change to ${id}${v ? `${v},` : ''} before it goes out. Nothing has been sent to the payer yet.`;
  if (p.mode === 'new') return `Saves ${id}${v} as a new draft claim (frequency 1).`;
  return `Saves draft ${id}${v}.`;
}
