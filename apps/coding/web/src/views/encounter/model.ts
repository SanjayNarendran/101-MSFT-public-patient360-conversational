// The encounter replay's view model: what the payload of GET /api/encounter/{csn} (SPEC 5.2) becomes on screen. Pure
// functions, no DOM. Fields E1 serves beyond SPEC 5.2 (the fixtures are captured from it by web/scripts/case_fixtures.py)
// are read when present and never required, so a population encounter with fewer of them draws the same way.

import type { Action, EncounterDetail, Finding, Note, NoteSpan, RecordCompare, Transcript } from '../../api';
import { dotted, fmtNum, fmtTime, toMs, type HeadlinePart } from '../../kit';

// Added fields -----------------------------------------------------------------------------------------------------

export type Fam = 'icd10cm' | 'icd10pcs' | 'cpt' | 'hcpcs';
export interface AdtRow { ts: string; event: string; unit: string; patient_class?: string; disposition?: string }
export interface Rung { id: string; label: string; title: string; weight?: number | null; amount: number | null }
export interface LevelLadder {
  id: string; record: string; label: string; kind?: 'pair'; rungs: { code: string; label: string; amount: number | null }[];
  billed: string; recomputed: string; delta: number | null; finding_id?: string | null; check_id?: string | null; note?: string;
  addon?: { code: string; label: string; amount: number | null }; version_id?: string;
}
export interface DrgRung { drg: string; title: string; weight: number | null; price: number }
/** One correction's share of a what-if, in the order the grouper applies them (as the server attributes it). */
export interface Attribution { finding_id: string; code: string; from_drg: string; to_drg: string; dollars: number; effect: string }

export interface DrgScenario {
  id: string; label: string; note?: string; rule_id?: string; rule?: { rule_id?: string; version?: string; version_id?: string; citation?: string };
  as_billed: { drg: string; title: string; weight: number; price: number; version_id: string };
  recomputed: { drg: string; title: string; weight: number; price: number; version_id: string };
  delta: number; family?: DrgRung[]; moves_with?: string[]; check_id?: string; result?: string;
  attribution?: Attribution[]; attribution_note?: string;
}
export interface ProLine { date: string; code: string; modifiers?: string[]; units?: number; what: string; amount: number; forecast?: boolean; rule?: string }
export interface ProClaim {
  label: string; year: string; delivery_date?: string; lines: ProLine[]; total: number; version_id?: string; note?: string;
  assumption?: string; difference?: number; compare?: { year: string; total: number; lines: ProLine[]; shift_days?: number };
  sources?: { rule_id: string; citation: string }[]; cpt_notice?: string; not_continuous?: string; status?: string;
  package?: { status?: string; bill_after?: string; f_codes?: Record<string, string>; summary?: string } | null;
  transition_2027?: { edd?: string; gestational_age_at_delivery?: string; transition?: string; patient_status?: string; not_continuous?: string; shift_days?: number; shift_basis?: string } | null;
}
export interface Check { check_id: string; module: string; kind: string; result: string; summary: string; detail?: Record<string, unknown>; rule_versions?: { rule_id: string; version_id: string; citation: string }[]; if_denied?: unknown }
export interface Query {
  query_id: string; prov_id: string; condition: string; format: string; new_diagnosis?: boolean; title: string; question: string;
  options: string[]; indicators: { text: string; source: string; ref: string }[]; sent_ts: string | null; drafted_ts: string | null;
  status: string; answer: string | null; kind?: string; finding_id?: string;
  if_answered?: Record<string, unknown>;
}
export interface Scenario { key: string; label: string; note?: string; when: { mode: 'reproduce' | 'reprice'; version?: string }; patch: Partial<EncX> }
export interface Mdm { billed: string; supported: string; rule: string; elements: { element: string; level: string; basis: string }[] }

export interface EncX extends EncounterDetail {
  title?: string; service_line?: string; adt?: AdtRow[];
  location?: { name: string; city?: string; fictional?: boolean };
  checks?: Check[]; queries?: Query[];
  compliance?: Record<string, unknown> & { statement?: string; model?: string; raw_score_change?: number };
  setting_contrast?: { words: string; as_coded_here: { setting: string; codes: string[]; rule_versions?: RuleRef[]; payment?: string };
    if_inpatient: { codes: string[]; drg: string; title: string; weight: number; price: number; version_id: string; rule_versions?: RuleRef[]; note?: string } };
  surgery?: { in_room: string; anesthesia_start: string; timeout: string; incision: string; procedure_end: string; out_of_room: string; anesthesia_end: string; laterality?: string };
  observation?: { start_ts: string; end_ts: string; hours: number; midnights: number };
  quality?: Record<string, any>;
  birth_certificate?: { due_date: string; status: string; differences: { field: string; worksheet: unknown; evidence: unknown; finding_id: string }[] };
  levels?: LevelLadder[]; pro_claim?: ProClaim; mdm?: Mdm;
  ob?: { episode: Record<string, unknown>; delivery: Record<string, any> | null };
  scenarios?: Scenario[];
}

export interface RuleRef { rule_id: string; version: string; version_id: string; citation?: string }

/** "FY2027 guidelines, Section IV.H" */
export const ruleCite = (rv: RuleRef[] | undefined): string => {
  const r = rv?.[0];
  if (!r) return '';
  // The section, not the whole reference: "Section IV.H", "Sections II.H and III.C"
  const secs = [...new Set([...(r.citation ?? '').matchAll(/\b([IVX]+\.[A-Z](?:\.\d+[a-z]?)*)\b/g)].map((m) => m[1]!))];
  const where = secs.length ? `Section${secs.length > 1 ? 's' : ''} ${secs.join(' and ')}` : (r.citation ?? '').replace(/https?:\/\/\S+/g, '').trim();
  return `${/GUIDELINES/.test(r.version_id) ? `ICD-10-CM guidelines ${r.version}` : r.version_id}${where ? `, ${where}` : ''}`;
};

export const X = (e: EncounterDetail): EncX => {
  const x = e as EncX;
  // A finding with no code to change names the question it raises (the action's payload carries the query id)
  const qs = (x as { queries?: Array<{ query_id: string; condition?: string }> }).queries ?? [];
  for (const f of x.findings as Array<Finding & { label?: string }>) {
    if (f.label || f.code_from || f.code_to) continue;
    const a = x.actions.find((y) => f.action_ids?.includes(y.action_id) && (y.payload as { query_id?: string } | undefined)?.query_id);
    const q = a && qs.find((y) => y.query_id === (a.payload as { query_id: string }).query_id);
    if (q?.condition) f.label = `Question · ${q.condition}`;
  }
  return x;
};

// Codes ------------------------------------------------------------------------------------------------------------

export function familyOf(code: string, fam?: string | null): Fam {
  if (fam === 'icd10cm' || fam === 'icd10pcs' || fam === 'cpt' || fam === 'hcpcs') return fam;
  if (/^\d{4}[0-9FTU]$/.test(code)) return 'cpt';
  if (code.length === 7 && /^[0-9BCDFGHX][0-9A-HJ-NP-Z]{6}$/.test(code)) return 'icd10pcs';
  return 'icd10cm';
}

export const codeText = (code: string, fam?: string | null): string => {
  const f = familyOf(code, fam);
  return f === 'icd10cm' ? dotted(code) : code;
};

export type SegStatus = 'coded' | 'proposed' | 'invalid' | 'unsupported' | 'query';
export interface Annot { ts: number; text: string; findingId: string }
export interface CodeRow {
  id: string;
  code: string;
  fam: Fam;
  label: string;
  /** When the evidence for it was sufficient. */
  from: number;
  status: SegStatus;
  /** When a billed code turned out wrong (its finding appeared). */
  badFrom: number | null;
  findingId: string | null;
  cc: string | null;
  poa: string | null;
  group: 'dx' | 'px' | 'pro' | 'query';
  replaces: string | null;
  annots: Annot[];
  spanIds: string[];
  note: string;
  billed: boolean;
  /** A billed code nobody disputes (no finding, no CC or MCC, not principal): drawn as a chip in a shared row. */
  minor: boolean;
  /** Why a billed code is wrong, in a few words. */
  why: string;
  /** The code's whole title where the label is its short name (ICD-10-PCS), for tooltips. */
  full?: string;
  /** Its CC or MCC doesn't count beside this principal diagnosis (the server's note). */
  ccNote?: string;
  /** A question answered and signed: when, and the answer. */
  closed?: { ts: number; text: string } | null;
  /** Added from a provider's answer after the stay (a follow-up coding change). */
  live?: boolean;
}

interface CcX { title?: string; cc_mcc_excluded?: boolean; cc_mcc_note?: string }
interface FinalX extends CcX { code: string; label: string; poa: string | null; line: number; cc_mcc: string | null; family?: string; record?: string; appears_ts?: string | null; span_ids?: string[]; status?: string; modifiers?: string[] }
interface SuggX extends CcX { code: string; label: string; action: string; from_code: string | null; finding_id: string; appears_ts: string; family?: string; record?: string; poa_from?: string; poa_to?: string; cc_mcc?: string | null; line?: number; reason?: string }

/** A procedure's short name from the server's title ("Low cervical cesarean (extraction of …)" → "Low cervical
 *  cesarean"); other codes keep their label. */
const named = (c: CcX & { label: string }): { label: string; full?: string } => {
  const short = c.title ? c.title.replace(/\s*\([^)]*\)\s*$/, '').trim() : '';
  return short ? { label: short, full: c.title } : { label: c.label };
};
const ccNote = (c: CcX): string | undefined => (c.cc_mcc_excluded ? c.cc_mcc_note ?? 'excluded with this principal diagnosis' : undefined);

/** One row per code on the strip, in claim order: billed codes, each replacement under the code it replaces, the codes
 *  to add, then the questions that wait for a provider's answer. */
export function codeRows(e: EncounterDetail): CodeRow[] {
  const finals = e.codes.final as unknown as FinalX[];
  const sugg = e.codes.suggested as unknown as SuggX[];
  const start = toMs(e.admit_ts);
  const fById = new Map(e.findings.map((f) => [f.finding_id, f]));
  const aTime = (s: { appears_ts?: string | null }) => (s.appears_ts ? toMs(s.appears_ts) : start);
  const spanTime = new Map<string, number>();
  for (const n of e.lanes.notes) for (const s of n.spans) spanTime.set(s.span_id, toMs(n.signed_ts ?? n.service_from));
  const pathA = new Map(e.codes.path_a.map((p) => [p.code, p]));
  const firstSpan = (code: string): number | null => {
    const p = pathA.get(code);
    if (!p) return null;
    const ts = p.span_ids.map((id) => spanTime.get(id)).filter((x): x is number => x != null);
    return ts.length ? Math.min(...ts) : null;
  };
  const rows: CodeRow[] = [];
  const sorted = [...finals].sort((a, b) => a.line - b.line);
  for (const c of sorted) {
    const fam = familyOf(c.code, c.family);
    const bad = sugg.find((s) => (s.action === 'remove' || s.action === 'replace') && s.from_code === c.code);
    const status: SegStatus = c.status === 'unsupported' ? 'unsupported' : c.status === 'invalid' || bad ? 'invalid' : 'coded';
    const from = c.appears_ts ? toMs(c.appears_ts) : firstSpan(c.code) ?? start;
    rows.push({
      id: `final:${c.code}:${c.line}`, code: c.code, fam, ...named(c), ccNote: ccNote(c), from, status,
      badFrom: status === 'coded' ? null : bad ? aTime(bad) : from, findingId: bad?.finding_id ?? null,
      cc: c.cc_mcc, poa: c.poa, group: fam === 'icd10pcs' ? 'px' : c.record === 'pro_claim' || fam === 'cpt' || fam === 'hcpcs' ? 'pro' : 'dx',
      replaces: null, annots: [], spanIds: c.span_ids ?? pathA.get(c.code)?.span_ids ?? [], note: '', billed: true, minor: false, why: '',
    });
  }
  // Replacements sit under the code they replace; additions follow the diagnoses; POA and sequencing become notes.
  for (const s of sugg) {
    const fam = familyOf(s.code, s.family);
    if (s.action === 'replace' && s.from_code) {
      const i = rows.findIndex((r) => r.billed && r.code === s.from_code);
      const row: CodeRow = {
        id: `sugg:${s.code}:${s.finding_id}`, code: s.code, fam, ...named(s), ccNote: ccNote(s), from: aTime(s), status: 'proposed', badFrom: null,
        findingId: s.finding_id, cc: s.cc_mcc ?? null, poa: s.poa_to ?? null, group: rows[i]?.group ?? 'dx', replaces: s.from_code,
        annots: [], spanIds: pathA.get(s.code)?.span_ids ?? [], note: '', billed: false, minor: false, why: '',
      };
      rows.splice(i >= 0 ? i + 1 : rows.length, 0, row);
    } else if (s.action === 'add') {
      let i = rows.length;
      while (i > 0 && rows[i - 1]!.group !== 'dx') i--;
      if (fam === 'icd10cm') {
        // After the billed diagnoses that come before it on the corrected claim.
        const line = s.line ?? 99;
        const j = rows.findIndex((r) => r.group === 'dx' && r.billed && expectedLine(e, r.code) > line);
        if (j >= 0) i = j;
      }
      rows.splice(i, 0, {
        id: `sugg:${s.code}:${s.finding_id}`, code: s.code, fam, ...named(s), ccNote: ccNote(s), from: aTime(s), status: 'proposed', badFrom: null,
        findingId: s.finding_id, cc: s.cc_mcc ?? null, poa: s.poa_to ?? null, group: fam === 'icd10pcs' ? 'px' : 'dx', replaces: null,
        annots: [], spanIds: pathA.get(s.code)?.span_ids ?? [], note: '', billed: false, minor: false, why: '',
      });
    }
  }
  for (const s of sugg) {
    if (s.action !== 'poa' && s.action !== 'sequence') continue;
    const target = s.action === 'poa' ? s.code : s.from_code ?? s.code;
    const row = rows.find((r) => r.billed && r.code === target);
    if (!row) continue;
    // Sequencing: the code that moves to the top, named on the row it takes the place of (or on its own row)
    const first = e.setting === 'inpatient' || e.setting === 'obstetric_inpatient' || e.setting === 'newborn' ? 'Principal' : 'First listed';
    const text = s.action === 'poa' ? `POA ${s.poa_from ?? '?'} → ${s.poa_to ?? '?'}` : s.from_code ? `${first} → ${codeText(s.code, s.family)}` : `Now ${first.toLowerCase()}`;
    row.annots.push({ ts: aTime(s), text, findingId: s.finding_id });
    if (!row.findingId) row.findingId = s.finding_id;
  }
  // Questions: indicators without a provider statement.
  const queries = X(e).queries ?? [];
  for (const f of e.findings) {
    if (f.type !== 'missing_documentation') continue;
    const fx = f as Finding & { appears_ts?: string; csn?: string };
    if (fx.csn && fx.csn !== e.csn) continue;
    const q = queries.find((x) => (f.action_ids ?? []).some((a) => actionQuery(e, a) === x.query_id));
    rows.push({
      id: `query:${f.finding_id}`, code: '', fam: 'icd10cm', label: q ? `Question · ${q.condition}` : `Question · ${shortSummary(f)}`,
      from: fx.appears_ts ? toMs(fx.appears_ts) : start, status: 'query', badFrom: null, findingId: f.finding_id, cc: null, poa: null,
      group: 'query', replaces: null, annots: [], spanIds: [], note: q ? (q.new_diagnosis ? 'new diagnosis' : '') : '', billed: false, minor: false, why: '',
    });
  }
  void fById;
  const principal = rows.find((r) => r.group === 'dx' && r.billed);
  for (const r of rows) {
    if (!r.billed || r.status === 'coded' || !r.findingId) continue;
    const f = fById.get(r.findingId);
    const repl = rows.find((x) => x.replaces === r.code);
    // Why the billed code is wrong, in the server's words: the rule the finding cites (what it decides), else the
    // finding's kind; a level names the code the evidence supports
    const rule = (f as (Finding & { rule?: { decides?: string } }) | undefined)?.rule;
    const edit = f ? editMessage(f) : '';
    r.why = !f ? '' : f.type === 'level' && repl ? `${repl.code} supported` : edit ? lowerFirst(edit) : rule?.decides ? lowerFirst(withoutLead(rule.decides, r.label)) : (TYPE_WORDS[f.type] ?? words(f.type)).toLowerCase();
  }
  for (const r of rows) {
    r.minor = r.billed && r.status === 'coded' && !r.findingId && !r.cc && !r.annots.length && r !== principal
      && !rows.some((x) => x.replaces === r.code);
  }
  // An operation's procedure codes read as a pair at the time of the procedure: each from the incision, and a code beside
  // a disputed one keeps its own line next to it rather than a chip below
  const incision = (X(e).surgery as { incision?: string } | null | undefined)?.incision;
  const surgical = rows.filter((r) => r.group === 'pro' && r.fam === 'cpt' && r.billed && /^\d{4}[0-9]$/.test(r.code) && !/^99\d{3}$/.test(r.code));
  if (incision && surgical.some((r) => !r.minor)) {
    for (const r of surgical) { r.from = toMs(incision); r.minor = false; }
  }
  return rows;
}

const lowerFirst = (t: string) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

/** An edit's message in the server's words ("29877 isn't reported with 29881 on the same knee"), wherever it serves it. */
export function editMessage(f: Finding): string {
  const x = f as Finding & { edit_message?: string; detail?: { edit_message?: string } };
  return x.edit_message ?? x.detail?.edit_message ?? '';
}

/** The CC or MCC exclusion the server notes on a finding ("MCC excluded with principal A41.9 (…)"). */
export function ccExclusion(f: Finding | undefined): string {
  const c = (f as (Finding & { cc_mcc?: { pdx_excluded?: boolean; note?: string } | string | null }) | undefined)?.cc_mcc;
  return c && typeof c === 'object' && c.pdx_excluded ? c.note ?? '' : '';
}

/** A sentence's lead ("Knee arthroscopy: ...") dropped when the label beside it already says it. */
export function withoutLead(text: string, label: string): string {
  const m = /^([^:]{3,60}):\s+(.+)$/.exec(text);
  return m && label.toLowerCase().startsWith(m[1]!.toLowerCase()) ? m[2]! : text;
}

// Words for what the payload names by id --------------------------------------------------------------------------------

/** A key the server sends, in words, for any key the word maps here don't know ("invalid_for_setting" → "Invalid for
 *  setting"): never a snake_case key on screen. */
export const words = (key: string | null | undefined): string => sentence(String(key ?? '').replace(/[_:]+/g, ' ').replace(/\s+/g, ' ').trim());

const ACRONYMS = ['ED', 'CKD', 'ICU', 'OR', 'PACU', 'HCC', 'POA', 'DRG', 'MCC', 'CC', 'APC', 'BMI', 'SpO2', 'eGFR', 'QBL', 'MAR', 'TH', 'ROS', 'H&P'];
/** Sentence case that keeps acronyms as they are written ("ed provider note" → "ED provider note", "Ckd" → "CKD"). */
export function sentence(t: string): string {
  const fixed = t.replace(/[A-Za-z&0-9]+/g, (w) => ACRONYMS.find((a) => a.toLowerCase() === w.toLowerCase()) ?? w);
  return fixed.charAt(0).toUpperCase() + fixed.slice(1);
}

const LAB_WORDS: Record<string, string> = {
  egfr: 'eGFR', creatinine: 'Creatinine', lactate: 'Lactate', wbc: 'White cells', hgb: 'Hemoglobin', sodium: 'Sodium', potassium: 'Potassium',
  bnp: 'BNP', bilirubin: 'Bilirubin', uacr: 'Urine albumin-creatinine ratio', blood_culture: 'Blood cultures', sputum_culture: 'Sputum culture',
};
const FLOW_WORDS: Record<string, string> = {
  spo2: 'SpO₂', hr: 'Heart rate', rr: 'Respiratory rate', temp_c: 'Temperature', map: 'MAP', sbp: 'Systolic', dbp: 'Diastolic', gcs: 'GCS',
  cam_icu: 'CAM-ICU', rass: 'RASS', qbl_ml: 'Blood loss (QBL)', cervix_cm: 'Cervix', weight_kg: 'Weight', o2_device: 'Oxygen device',
};

/** An evidence reference in words: "lab:egfr@2025-10-20T13:12" → "eGFR · 20 Oct 2025", "note:c2-n01" → the note's title,
 *  "pro_charge:C3-PC-02" → "professional charge, line 2". */
export function refWords(e: EncounterDetail, ref: string): string {
  const at = ref.indexOf('@');
  const head = at < 0 ? ref : ref.slice(0, at), ts = at < 0 ? '' : ref.slice(at + 1);
  const [kind, id = ''] = head.split(':') as [string, string?];
  const when = ts && /^\d{4}-\d{2}-\d{2}/.test(ts) ? ` · ${fmtDay(ts)}` : '';
  switch (kind) {
    case 'lab': return `${LAB_WORDS[id] ?? sentence(id.replace(/_/g, ' '))}${when}`;
    case 'flowsheet': return `${FLOW_WORDS[id] ?? sentence(id.replace(/_/g, ' '))}${when}`;
    case 'note': {
      const n = e.lanes.notes.find((x) => x.note_id === id);
      return n ? sentence(n.title) : 'Note';
    }
    case 'transcript': {
      const turn = /#turn:(\d+)/.exec(ref)?.[1];
      return `Recording${turn ? `, turn ${turn}` : ''}`;
    }
    case 'pro_charge': { const line = /(\d+)$/.exec(id)?.[1]; return `Professional charge${line ? `, line ${Number(line)}` : ''}`; }
    case 'cdi_query': return queryWords(e, id);
    case 'mar': return `Medication record${when}`;
    case 'ob_delivery': return 'Delivery record';
    case 'adt': return `Admission, transfer and discharge record${when}`;
    case 'order': return `Order${when}`;
    case 'claim': case 'remit': return `${kind === 'claim' ? 'Claim' : 'Remittance'} ${id}`;
    // Any other source by its kind in words, never its id
    default: return words(kind);
  }
}

const fmtDay = (ts: string): string => {
  const d = new Date(`${ts.slice(0, 10)}T00:00:00`);
  return `${d.getDate()} ${d.toLocaleString('en-US', { month: 'short' })} ${d.getFullYear()}`;
};

/** A query by its subject: "c5-q01" → "the query on hemoglobin after blood loss". */
export function queryWords(e: EncounterDetail, id: string): string {
  const q = (X(e).queries ?? []).find((x) => x.query_id === id);
  return q?.condition ? `the query on ${q.condition}` : 'the query';
}

/** Ids the server writes into its sentences, in words: queries by their subject, actions by their kind. */
export function humanize(e: EncounterDetail, text: string, actions: { action_id: string; kind: string }[] = e.actions): string {
  return text
    // "Query c4-q01 in …" (the verb before the id) reads "The query on kidney function in …"
    .replace(/\b([Qq])uery (c\d+-q\d+)\b/g, (_m, q: string, id: string) => { const w = queryWords(e, id); return q === 'Q' ? w.charAt(0).toUpperCase() + w.slice(1) : w; })
    .replace(/\b(c\d+-q\d+)\b/g, (m) => queryWords(e, m))
    // A target system by its name ("epic:coding" → "the Epic coding workqueue")
    .replace(/\b(?:epic|clearinghouse|cms|nc):[A-Za-z0-9_]+\b/g, (m) => (TARGET_WORDS[m] ? `the ${TARGET_WORDS[m]}` : words(m)))
    .replace(/\b(c\d+-a\d+(?:-f\d+)?)\b/g, (m) => { const a = actions.find((x) => x.action_id === m); return a ? `the ${(ACTION_WORDS[a.kind] ?? words(a.kind)).toLowerCase()}` : m; });
}

/** A target system by name (E2's label when it sends one). */
export const TARGET_WORDS: Record<string, string> = {
  'epic:inbasket': 'Epic In Basket', 'epic:coding': 'Epic coding workqueue', 'epic:claims': 'Epic claims', 'epic:charges': 'Epic charge router',
  'epic:problem_list': 'Epic problem list', 'clearinghouse:837P': 'Clearinghouse · 837P', 'clearinghouse:837I': 'Clearinghouse · 837I',
  'cms:hqr': 'CMS Hospital Quality Reporting', 'nc:vital_records': 'NC vital records',
};
export const targetWords = (a: { target_system?: string; target_label?: unknown }): string =>
  (typeof a.target_label === 'string' && a.target_label) || TARGET_WORDS[a.target_system ?? ''] || words(a.target_system);

/** A version id written into a sentence, by its family's name ("pfs-cy2026" → "Physician fee schedule CY2026"). */
export function versionIdWords(text: string): string {
  return text
    .replace(/\bpfs-cy(\d{4}) physician fee schedule/gi, 'CY$1 physician fee schedule')
    .replace(/^pfs-cy(\d{4})\b/i, 'The CY$1 physician fee schedule')
    .replace(/\bpfs-cy(\d{4})\b/gi, 'the CY$1 physician fee schedule')
    .replace(/\bopps-cy(\d{4})\b/gi, 'the CY$1 outpatient PPS');
}

/** Findings that set the note against the recording (a "conflict" query), for the conflict marks. */
export function conflictFindings(e: EncounterDetail): Set<string> {
  const out = new Set<string>();
  for (const q of X(e).queries ?? []) if (q.kind === 'conflict' && q.finding_id) out.add(q.finding_id);
  for (const f of e.findings) {
    if (f.evidence.some((ev) => ev.kind === 'unsigned_draft') && f.evidence.some((ev) => ev.kind === 'transcript')) out.add(f.finding_id);
  }
  return out;
}

/** How a span reads: a conflict only where a finding sets it against the recording; a pertinent negative ("No leg
 *  swelling") is neutral; an indicator starts a question; a provider statement can support a code. */
export function spanClass(conflicts: Set<string>, sp: { kind?: string; assertion?: string; finding_ids: string[] }): string {
  if (sp.finding_ids.some((f) => conflicts.has(f))) return 'sp conf';
  if (sp.kind === 'indicator') return 'sp i';
  if (sp.assertion === 'absent') return 'sp neg';
  return 'sp a';
}

// PC-08 as served -----------------------------------------------------------------------------------------------------

export interface Pc08 { measure?: string; first_severe?: string; confirmed?: string; first_treatment?: string; met?: boolean; summary?: string; [k: string]: unknown }

// The field names the server uses for a timestamp the clock can start from, as words
const CLOCK_FROM: Record<string, string> = { first_severe: 'the first severe reading', confirmation: 'the confirming reading', confirmed: 'the confirming reading' };

/** The minutes the server reports for PC-08 and the timestamp its field says they count from. The view keeps no
 *  clock of its own: with no minutes field served, it shows the timestamps alone. */
export function pc08Clock(p: Pc08): { minutes: number; from: string; start: string | null } | null {
  const fields = Object.entries(p).filter(([k, v]) => typeof v === 'number' && /^minutes(_|$)/.test(k)) as [string, number][];
  if (!fields.length) return null;
  const [key, minutes] = fields.find(([k]) => k === 'minutes') ?? fields.find(([k]) => /first_severe/.test(k)) ?? fields[0]!;
  const named = /^minutes_(?:from|after|since)_(\w+)$/.exec(key)?.[1] ?? (typeof p.clock_start === 'string' ? p.clock_start : '');
  const start = typeof p[named] === 'string' ? (p[named] as string) : named === 'confirmation' ? p.confirmed ?? null : null;
  return { minutes, from: CLOCK_FROM[named] ?? named.replace(/_/g, ' '), start };
}

/** The PC-08 timestamps the server sends, in order, each named by its field. */
export function pc08Stamps(p: Pc08): { key: string; ts: string; words: string }[] {
  return ([['first_severe', 'first severe reading'], ['confirmed', 'confirming reading'], ['first_treatment', 'first treatment']] as const)
    .filter(([k]) => typeof p[k] === 'string').map(([k, w]) => ({ key: k, ts: p[k] as string, words: w }));
}

/** The served PC-08 record in a line: result and minutes, then where the clock starts and stops in the server's
 *  sentences (else each timestamp it carries). */
export function pc08Line(p: Pc08): string {
  const clock = pc08Clock(p);
  const said = [p.clock, p.clock_stop].filter((x): x is string => typeof x === 'string' && !!x);
  const stamps = said.length ? [] : pc08Stamps(p).map((x) => `${x.words} ${fmtTime(toMs(x.ts))}`);
  return [p.summary ?? '', p.met == null ? '' : p.met ? 'met' : 'not met', clock ? `${clock.minutes} min from ${clock.from}` : '', ...said, ...stamps]
    .filter(Boolean).join(' · ');
}

export const pc08Tip = (p: Pc08): string[] => [p.measure ?? 'PC-08', ` · ${pc08Line(p)}`];

function expectedLine(e: EncounterDetail, code: string): number {
  const f = (e.codes.final as unknown as FinalX[]).find((c) => c.code === code);
  return f?.line ?? 99;
}

function actionQuery(e: EncounterDetail, actionId: string): string | null {
  const a = e.actions.find((x) => x.action_id === actionId);
  const q = a && a.kind === 'cdi_query' ? (a.payload as { query_id?: string }).query_id : null;
  return q ?? null;
}

export function shortSummary(f: Finding): string {
  const s = f.summary.split(/(?<=\.)\s/)[0] ?? f.summary;
  return s.length > 70 ? `${s.slice(0, 68)}…` : s;
}

// Findings, words ------------------------------------------------------------------------------------------------------

export const TYPE_WORDS: Record<string, string> = {
  missing_documentation: 'Indicators without a provider statement', documented_not_coded: 'Documented, not coded',
  coded_unsupported: 'Coded without support', too_vague: 'Too vague', sequencing: 'Sequencing', poa: 'Present on admission',
  invalid_for_date: 'Invalid for the date', invalid_for_setting: 'Wrong for the setting', edit_failure: 'Fails an edit',
  record_mismatch: 'Records disagree', status: 'Patient status', level: 'Visit level', hcc_gap: 'Risk adjustment gap',
  query_open: 'Question open',
};
export const ACTION_WORDS: Record<string, string> = {
  cdi_query: 'Question to the provider', coding_change: 'Coding change', claim_hold: 'Claim hold', replacement_claim: 'Replacement claim',
  void_claim: 'Void claim', appeal: 'Appeal packet', charge_correction: 'Charge correction', quality_fix: 'Quality data fix',
  birth_certificate_correction: 'Birth certificate correction', problem_list_add: 'Problem list item',
};
export const STATE_WORDS: Record<string, string> = {
  drafted: 'Drafted', approved: 'Approved', submitted: 'Submitted', acknowledged: 'Acknowledged', rejected: 'Rejected',
  retrying: 'Retrying', done: 'Done', withdrawn: 'Withdrawn', reversed: 'Reversed',
};
export const TIER_WORDS: Record<string, string> = { auto: 'Acts alone', approve: 'Needs approval', escalate: 'Escalates' };
export const RECORD_WORDS: Record<string, string> = {
  facility_claim: 'Facility claim', pro_claim: 'Professional claim', ecqm: 'eCQM', psi_hac: 'PSI and HAC', risk_model: 'Risk model',
  birth_certificate: 'Birth certificate', problem_list: 'Problem list', state_file: 'State discharge data', hcc: 'HCC', registry: 'Registry',
};

/** The finding's change in code terms: "add G93.41", "O14.13 → O14.14", "99285 → 99284". */
export function changeText(f: Finding): string {
  const fam = (c: string) => codeText(c);
  if (f.code_from && f.code_to && f.code_from !== f.code_to) return `${fam(f.code_from)} → ${fam(f.code_to)}`;
  if (f.code_to && !f.code_from) return `Add ${fam(f.code_to)}`;
  if (f.code_from && !f.code_to) return `Remove ${fam(f.code_from)}`;
  if (f.code_from && f.code_to) {
    const fx = f as Finding & { poa_from?: string; poa_to?: string };
    if (fx.poa_from !== fx.poa_to) return `${fam(f.code_from)} POA ${fx.poa_from} → ${fx.poa_to}`;
    return fam(f.code_from);
  }
  return (f as Finding & { label?: string }).label ?? TYPE_WORDS[f.type] ?? words(f.type);
}

export function money(v: number | null | undefined, cents = false): string {
  if (v == null) return '–';
  return fmtNum(v, cents ? 'usd_cents' : 'usd');
}

// Ladders ----------------------------------------------------------------------------------------------------------

export interface Ladder {
  id: string;
  title: string;
  sub: string;
  kind: 'drg' | 'level' | 'pair';
  rungs: Rung[];
  billed: string;
  recomputed: string;
  delta: number;
  /** When the evidence on the strip is enough to move the claim (null: from the start). */
  moveAt: number | null;
  scenario: boolean;
  findingId: string | null;
  note: string;
  billedBad: boolean;
  unit: string;
  /** A payer-review what-if: the difference is money at risk, never added to the claim. */
  risk: boolean;
  /** A pending question's answer, for planning: the DRG if the physician documents the condition. */
  ifYes: boolean;
  /** What the answer would document, in the query's own option words ("Acute blood loss anemia"). */
  ifWhat?: string;
  /** Prices in cents (when the difference has cents, every rung shows them too). */
  cents: boolean;
  /** The pricing method in the server's words, for the sub line's tooltip. */
  subTitle?: string;
  /** Each correction's share of the difference, and the server's note on it. */
  attribution: Attribution[];
  attributionNote: string;
  /** The server's CC/MCC exclusion note by code, for codes that take no step. */
  ccNotes?: Record<string, string>;
}

// Grouper titles arrive in capitals from the live grouper; the view writes them as sentences, keeping the acronyms
const ACRONYM = /^(MV|MCC|CC|CC\/MCC|O\.R\.|ECMO|AMI|HIV|CABG|PCI|COPD|CVA|TIA|GI|ENT|DRG|MDC|AIDS|TB|UTI|W\/O|W\/MCC|W\/CC|ICD|PDX|SDX|>96|<96)$/;
export function drgTitle(t: string | null | undefined): string {
  if (!t || t !== t.toUpperCase() || !/[A-Z]{4}/.test(t)) return t ?? '';
  const out = t.split(/\s+/).map((w, i) => (ACRONYM.test(w) ? w : i ? w.toLowerCase() : w.charAt(0) + w.slice(1).toLowerCase())).join(' ');
  return out;
}

/** The family's DRGs once each, in order of weight (the live family can list a DRG twice). */
function familyOnce(fam: DrgRung[]): DrgRung[] {
  return uniq(fam.map((r) => ({ ...r, title: drgTitle(r.title) })));
}

/** A scenario's kind: a payer's review puts money at risk; a question's answer is for planning. */
const isIfAnswered = (s: DrgScenario): boolean => s.id.startsWith('if_answered') || (s.rule_id ?? s.rule?.rule_id) === 'QUERY-TEMPLATE';

/** The rule behind a scenario by its name in the registry, never a bare address. */
function ruleWords(e: EncounterDetail, s: DrgScenario): string {
  const r = s.rule;
  if (!r) return '';
  const v = e.versions.selected.find((x) => x.version_id === r.version_id);
  if (v) return v.label;
  if (r.citation && !/^https?:/.test(r.citation)) return r.citation;
  return [r.rule_id, r.version].filter(Boolean).join(' ');
}

/** The words the DRGs of one family share ("Cesarean Section without Sterilization"), and what sets each apart. */
export function familyWords(titles: string[]): { stem: string; rest: string[] } | null {
  if (titles.length < 2) return null;
  const words = titles.map((t) => t.split(/\s+/));
  let n = 0;
  while (words.every((w) => w.length > n + 1 && w[n] === words[0]![n])) n++;
  // Stop before a trailing "with" or "without", which belongs to the part that differs
  while (n > 0 && /^(with|without|w\/o|w)$/i.test(words[0]![n - 1]!)) n--;
  if (n < 2) return null;
  return { stem: words[0]!.slice(0, n).join(' '), rest: words.map((w) => w.slice(n).join(' ')) };
}

const rungsOf = (family: DrgRung[]): { stem: string | null; rungs: Rung[] } => {
  const fam = familyOnce(family);
  const fw = familyWords(fam.map((r) => r.title));
  return { stem: fw?.stem ?? null, rungs: fam.map((r, i) => ({ id: r.drg, label: `DRG ${r.drg}`, title: fw ? fw.rest[i]! : r.title, weight: r.weight, amount: r.price })) };
};

/** A pair rung's words without repeating its codes: "Both lines", "Chondroplasty included". */
function pairWords(code: string, label: string): string {
  const [head, ...rest] = label.split(', ');
  const tail = rest.join(', ');
  if (!tail) return label;
  return head!.startsWith(code.split('+')[0]!) ? tail.charAt(0).toUpperCase() + tail.slice(1) : head!;
}

export function ladders(e: EncounterDetail, rows: CodeRow[]): Ladder[] {
  const x = X(e);
  const out: Ladder[] = [];
  const d = e.drg as EncounterDetail['drg'] & { applies?: boolean; family?: DrgRung[]; scenarios?: DrgScenario[]; moves_with?: string[]; delta?: number };
  const moveAt = (codes: string[] | undefined): number | null => {
    if (!codes?.length) return null;
    const ts = rows.filter((r) => codes.includes(r.code) && !r.billed).map((r) => r.from);
    return ts.length ? Math.max(...ts) : null;
  };
  if (d.as_billed?.drg) {
    const fam = d.family?.length ? d.family : uniq([d.as_billed, d.recomputed].map((r) => ({ drg: r.drg, title: r.title, weight: r.weight, price: r.price })));
    const delta = d.delta ?? d.recomputed.price - d.as_billed.price;
    const moved = d.as_billed.drg !== d.recomputed.drg;
    const br = (d as { base_rate?: { amount: number; basis: string } }).base_rate;
    const sub = `MS-DRG, ${e.payer.name} · ${br ? `${br.basis === 'nc_medicaid' ? 'NC Medicaid' : 'Medicare'} weights × ${e.hospital.short}'s base rate ${money(br.amount, true)}` : e.drg.payer_method.split(':')[0]!}`;
    const rf = rungsOf(fam);
    out.push({
      id: 'drg', title: rf.stem ?? `MS-DRG, ${e.payer.name}`, sub, subTitle: e.drg.payer_method, kind: 'drg',
      rungs: rf.rungs,
      billed: d.as_billed.drg, recomputed: d.recomputed.drg, delta,
      moveAt: moved ? moveAt(d.moves_with?.length ? d.moves_with : rows.filter((r) => !r.billed && r.status === 'proposed').map((r) => r.code)) : null,
      scenario: false, findingId: e.findings.find((f) => (f.dollars_delta ?? 0) !== 0 && f.record === 'facility_claim')?.finding_id ?? null,
      note: '', billedBad: moved && delta < 0, unit: 'weight', risk: false, ifYes: false, cents: hasCents(delta),
      attribution: [], attributionNote: '',
    });
    for (const s of d.scenarios ?? []) {
      const sf = s.family?.length ? s.family : uniq([s.as_billed, s.recomputed].map((r) => ({ drg: r.drg, title: r.title, weight: r.weight, price: r.price })));
      const ifYes = isIfAnswered(s);
      out.push({
        id: `scenario:${s.id}`, title: s.label, sub: ifYes ? '' : ruleWords(e, s), kind: 'drg',
        rungs: stepRungs(rungsOf(sf).rungs, s),
        billed: s.as_billed.drg, recomputed: s.recomputed.drg, delta: s.delta, moveAt: ifYes ? null : moveAt(s.moves_with), scenario: true,
        findingId: null, note: s.note ?? '', billedBad: false, unit: 'weight', risk: !ifYes, ifYes, ifWhat: ifYes ? answerOption(e, s.id) : undefined,
        cents: hasCents(s.delta), attribution: s.attribution ?? [], attributionNote: s.attribution_note ?? '',
        ccNotes: Object.fromEntries(rows.filter((r) => r.ccNote).map((r) => [r.code, r.ccNote!])),
      });
    }
  }
  // A visit level beside a DRG shows only when it moves; a claim-line ladder that repeats a level's move shows once
  const drgShown = out.some((l) => l.id === 'drg');
  const seenMoves = new Set<string>();
  for (const l of x.levels ?? []) {
    if (drgShown && l.billed === l.recomputed) continue;
    const move = `${l.billed}>${l.recomputed}`;
    if (l.billed !== l.recomputed && seenMoves.has(move)) continue;
    seenMoves.add(move);
    const f = l.finding_id ? e.findings.find((g) => g.finding_id === l.finding_id) : null;
    const fx = f as (Finding & { appears_ts?: string }) | null;
    out.push({
      id: `level:${l.id}`, title: l.label, sub: versionIdWords(l.note ?? ''), kind: l.kind === 'pair' ? 'pair' : 'level',
      rungs: l.rungs.map((r) => ({ id: r.code, label: r.code.replace('+', ' + '), title: l.kind === 'pair' ? pairWords(r.code, r.label) : r.label, amount: r.amount })),
      billed: l.billed, recomputed: l.recomputed, delta: l.delta ?? 0,
      moveAt: l.billed !== l.recomputed ? (fx?.appears_ts ? toMs(fx.appears_ts) : null) : null, scenario: false,
      findingId: l.finding_id ?? null, note: l.addon ? `With the add-on ${l.addon.code}, ${money(l.addon.amount, true)}.` : '',
      billedBad: l.billed !== l.recomputed, unit: 'amount', risk: false, ifYes: false, cents: hasCents(l.delta ?? 0) || l.rungs.some((r) => hasCents(r.amount)),
      attribution: [], attributionNote: '',
    });
  }
  return out;
}

const hasCents = (v: number | null | undefined): boolean => v != null && Math.abs(Math.round(v * 100) % 100) > 0;

/** The option a question's what-if assumes, from the query's own answer options ("Acute blood loss anemia"). */
function answerOption(e: EncounterDetail, scenarioId: string): string | undefined {
  const fid = scenarioId.replace(/^if_answered:/, '');
  const q = (X(e).queries ?? []).find((x) => x.finding_id === fid) ?? (X(e).queries ?? []).find((x) => x.if_answered);
  const keys = Object.keys((q?.if_answered as Record<string, unknown> | null | undefined) ?? {}).filter((k) => k !== 'detail');
  return keys[0];
}

/** A what-if the server attributes code by code reads as a ladder of DRGs: the claim as billed without these codes, then
 *  the rung each code reaches as it is added. The money is the rungs' prices, never a per-code amount that would depend
 *  on the order the codes are added. */
function stepRungs(rungs: Rung[], s: DrgScenario): Rung[] {
  const steps = (s.attribution ?? []).filter((a) => a.from_drg !== a.to_drg);
  if (!steps.length) return rungs;
  return rungs.map((r) => {
    if (r.id === s.as_billed.drg) return { ...r, title: 'without these codes' };
    const by = steps.filter((a) => a.to_drg === r.id).map((a) => codeText(a.code));
    return by.length ? { ...r, title: `with ${by.join(', ')}` } : r;
  });
}

function uniq<T extends { drg: string }>(rows: T[]): T[] {
  const seen = new Set<string>();
  return rows.filter((r) => (seen.has(r.drg) ? false : (seen.add(r.drg), true)));
}

// Records ------------------------------------------------------------------------------------------------------------

export const RECORD_GROUPS: { id: string; label: string; kinds: string[] }[] = [
  { id: 'facility', label: 'Facility claim', kinds: ['facility_claim'] },
  { id: 'pro', label: 'Professional claims', kinds: ['pro_claim'] },
  { id: 'quality', label: 'Quality measures', kinds: ['ecqm', 'psi_hac'] },
  { id: 'certs', label: 'Certificates and registries', kinds: ['birth_certificate', 'registry'] },
  { id: 'state', label: 'State file', kinds: ['state_file'] },
  { id: 'problems', label: 'Problem list', kinds: ['problem_list'] },
  { id: 'hcc', label: 'HCC', kinds: ['hcc', 'risk_model'] },
];

export interface RecordGroup { id: string; label: string; records: RecordCompare[]; differ: number }

export function recordGroups(e: EncounterDetail): RecordGroup[] {
  return RECORD_GROUPS.map((g) => {
    const records = e.records.filter((r) => g.kinds.includes(r.record));
    return { id: g.id, label: g.label, records, differ: records.filter((r) => r.status !== 'agree').length };
  });
}

/** "absent" and blanks read as a dash; codes get their dots. */
export function recordValue(v: string): string {
  if (!v || v === 'absent') return '—';
  return v.replace(/\b([A-TV-Z]\d{2}[0-9A-Z]{1,4})\b/g, (m) => (/^[A-Z]\d{2}[0-9A-Z]+$/.test(m) && !/^\d/.test(m) ? dotted(m) : m));
}

// Notes and spans ------------------------------------------------------------------------------------------------------

export interface SpanX extends NoteSpan { kind?: string; code?: string }

export function spansIn(n: Note): SpanX[] { return n.spans as SpanX[]; }

/** A note's lead span for its card: one tied to a finding first, then a provider statement. */
export function leadSpan(n: Note, preferFinding?: string | null): SpanX | null {
  const spans = spansIn(n);
  if (preferFinding) {
    const s = spans.find((x) => x.finding_ids.includes(preferFinding));
    if (s) return s;
  }
  return spans.find((x) => x.finding_ids.length && x.kind !== 'indicator') ?? spans.find((x) => x.finding_ids.length) ?? null;
}

export const isProvider = (n: Note): boolean => !['nursing', 'dietitian'].includes(n.kind);

export const NOTE_KIND: Record<string, string> = {
  hp: 'H&P', progress: 'Progress', consult: 'Consult', op: 'Operative', procedure: 'Procedure', discharge: 'Discharge',
  ed: 'ED provider', clinic: 'Office visit', delivery: 'Delivery', anesthesia: 'Anesthesia', nursing: 'Nursing', dietitian: 'Dietitian',
  addendum: 'Addendum',
};

// Transcripts ---------------------------------------------------------------------------------------------------------

export interface TurnX { ts: string; speaker: string; role: string; text: string; span_ids: string[]; turn?: number; spans?: { span_id: string; start: number; end: number; text: string; finding_ids: string[] }[] }
export const turnsOf = (t: Transcript): TurnX[] => t.turns as TurnX[];

// Actions ---------------------------------------------------------------------------------------------------------

export interface LifeStep { state: string; ts: string; offset_s?: number | null; detail: Record<string, unknown> }
export interface ActionX extends Action {
  finding_ids?: string[]; expected_sequence?: string[]; lifecycle?: LifeStep[]; lifecycle_note?: string; script?: LifeStep[];
  /** What the action waits for (the server's key) and its next step in words. */
  waiting_on?: string | null; next_step?: string | null; depends_on?: string[]; dollars?: number | null;
  /** E2's short title for the action and the role that approves it, when served. */
  title?: string | null; approver_role?: string | null;
}

/** What an action waits for, when the server's own words aren't at hand (fixture mode, between an event and its refresh). */
export const WAIT_WORDS: Record<string, string> = {
  approval: 'Waits for approval', veto: 'Sends when its veto window closes', dependency: 'Waits for another action', escalation: 'Escalated',
  condition: 'Kept ready', payer: 'Waits for the payer', review: 'Held for review', sending: 'Being sent', target: 'Waits for the answer',
  answer: "Waits for the provider's answer", signature: 'Answered; waits for the signature', release: 'Held until the coding work is done',
  retry: 'Rejected; retry after the fix',
};

/** What the action waits for: the server's key, else the one its state and newest event imply (an acknowledged
 *  question with an answer in its detail is answered and not yet signed). */
export function waitingOf(a: ActionX): string | null {
  if (a.waiting_on) return a.waiting_on;
  const last = a.events[a.events.length - 1];
  switch (a.state) {
    case 'drafted': return (a.depends_on ?? []).length ? 'dependency' : 'approval';
    case 'approved': return 'sending';
    case 'submitted': case 'retrying': return 'target';
    case 'acknowledged': return a.kind !== 'cdi_query' ? 'target' : last?.detail && 'answer' in last.detail ? 'signature' : 'answer';
    case 'rejected': return 'retry';
    default: return null;
  }
}

/** What a person can do with an action in its state. */
export function verbsFor(a: Action): { verb: 'approve' | 'withdraw' | 'submit' | 'retry' | 'reverse'; label: string; kind: 'primary' | 'outline' | 'ghost' }[] {
  const what = ACTION_WORDS[a.kind]?.toLowerCase() ?? 'action';
  switch (a.state) {
    case 'drafted':
      return a.tier === 'auto'
        ? [{ verb: 'submit', label: `Send the ${what}`, kind: 'primary' }, { verb: 'withdraw', label: 'Withdraw', kind: 'ghost' }]
        : [{ verb: 'approve', label: `Approve the ${what}`, kind: 'primary' }, { verb: 'withdraw', label: 'Withdraw', kind: 'ghost' }];
    case 'approved': return [{ verb: 'submit', label: `Send the ${what}`, kind: 'primary' }, { verb: 'withdraw', label: 'Withdraw', kind: 'ghost' }];
    case 'rejected': return [{ verb: 'retry', label: 'Fix and resend', kind: 'primary' }];
    case 'acknowledged': case 'done': return a.kind === 'cdi_query' ? [] : [{ verb: 'reverse', label: 'Reverse it', kind: 'ghost' }];
    default: return [];
  }
}

// The stay ----------------------------------------------------------------------------------------------------------

export function domainOf(e: EncounterDetail): [number, number] {
  const x = X(e);
  const a = toMs(e.admit_ts);
  let b = toMs(e.discharge_ts ?? e.now_ts);
  // Notes signed after discharge and questions drafted the same day stay on the strip.
  for (const n of e.lanes.notes) if (n.signed_ts && !(n as Note & { other_encounter?: boolean }).other_encounter) b = Math.max(b, Math.min(toMs(n.signed_ts), b + 12 * 3600e3));
  for (const q of x.queries ?? []) if (q.drafted_ts) { const t = toMs(q.drafted_ts); if (t - b < 6 * 3600e3 && t > b) b = t; }
  const span = Math.max(b - a, 3600e3);
  const pad = Math.max(span * 0.035, 10 * 60e3);
  return [a - pad, b + pad];
}

export const SETTING_WORDS: Record<string, string> = {
  inpatient: 'inpatient stay', observation: 'emergency visit and observation stay', emergency: 'emergency visit',
  outpatient_surgery: 'outpatient surgery', clinic: 'clinic visit', obstetric_inpatient: 'delivery stay', newborn: 'newborn stay',
};

/** "3 nights" or "5 hours". */
export function stayLength(e: EncounterDetail): string {
  const a = toMs(e.admit_ts), b = toMs(e.discharge_ts ?? e.now_ts);
  const da = new Date(a), db = new Date(b);
  const nights = Math.round((new Date(db.getFullYear(), db.getMonth(), db.getDate()).getTime() - new Date(da.getFullYear(), da.getMonth(), da.getDate()).getTime()) / 864e5);
  if (nights >= 1) return `${nights} night${nights === 1 ? '' : 's'}`;
  const h = (b - a) / 3600e3;
  return h >= 1.5 ? `${Math.round(h)} hours` : `${Math.round(h * 60)} minutes`;
}

// The stay as the actions leave it ---------------------------------------------------------------------------------------

type FollowPayload = { from_query?: string | null; add?: { code: string; poa?: string | null; label?: string }[]; replace?: { from: string; to: string }[]; answer?: string | null };
const doneAt = (a: ActionX, states: string[]): number | null => {
  const ev = [...a.events].reverse().find((x) => states.includes(x.state));
  return ev ? toMs(ev.ts) : null;
};

/** The code rows once the actions on the stay have moved: a question the provider answered and signed is closed, and a
 *  coding change drafted from that answer adds its codes (hatched while it waits for approval, solid once the coding
 *  system has them), each replaced code turning wrong. Answers come after the stay, so their codes sit at its end. */
export function liveRows(e: EncounterDetail, rows: CodeRow[], actions: ActionX[]): CodeRow[] {
  const end = toMs(e.discharge_ts ?? e.now_ts);
  const at = (t: number | null) => Math.min(t ?? end, end);
  let out = rows.map((r) => ({ ...r }));
  for (const a of actions) {
    if (a.csn && a.csn !== e.csn) continue;
    if (a.kind === 'cdi_query' && a.state === 'done') {
      const ans = [...a.events].reverse().find((x) => x.detail && typeof x.detail.answer === 'string')?.detail.answer as string | undefined;
      for (const r of out) {
        if (r.group === 'query' && r.findingId && (a.finding_ids ?? []).includes(r.findingId)) r.closed = { ts: at(doneAt(a, ['done'])), text: ans ?? 'Answered' };
      }
    }
    const p = a.payload as FollowPayload;
    if (a.kind !== 'coding_change' || !p.from_query || ['withdrawn', 'reversed', 'rejected'].includes(a.state)) continue;
    const landed = a.state === 'acknowledged' || a.state === 'done';
    const t = at(doneAt(a, ['drafted']) ?? null);
    const fid = (a.finding_ids ?? [])[0] ?? null;
    const status: SegStatus = landed ? 'coded' : 'proposed';
    const words = p.answer ? `from the answer: ${p.answer}` : 'from the answer';
    let k = 0;
    for (const add of p.add ?? []) {
      if (out.some((r) => r.code === add.code && !r.replaces)) continue;
      out.push({ id: `live:${a.action_id}:${add.code}`, code: add.code, fam: 'icd10cm', label: add.label ?? (k++ ? '' : words), from: t, status, badFrom: null,
        findingId: fid, cc: null, poa: add.poa ?? null, group: 'dx', replaces: null, annots: [], spanIds: [], note: '', billed: false, minor: false, why: '', live: true });
    }
    for (const rep of p.replace ?? []) {
      if (out.some((r) => r.code === rep.to)) continue;
      const i = out.findIndex((r) => r.billed && r.code === rep.from);
      if (i < 0) {
        // A diagnosis on the charge the strip doesn't draw as a row (a clinic claim's pointers): the new code says what it replaces
        out.push({ id: `live:${a.action_id}:${rep.to}`, code: rep.to, fam: 'icd10cm', label: `in place of ${codeText(rep.from)}`, from: t, status, badFrom: null, findingId: fid,
          cc: null, poa: null, group: 'dx', replaces: rep.from, annots: [], spanIds: [], note: '', billed: false, minor: false, why: '', live: true });
        continue;
      }
      const was = out[i]!;
      out[i] = { ...was, status: 'invalid', badFrom: t, findingId: was.findingId ?? fid, why: was.why || `${codeText(rep.to)} ${words}`, minor: false };
      out.splice(i + 1, 0, { id: `live:${a.action_id}:${rep.to}`, code: rep.to, fam: was.fam, label: '', from: t, status, badFrom: null, findingId: fid,
        cc: null, poa: null, group: was.group, replaces: rep.from, annots: [], spanIds: [], note: '', billed: false, minor: false, why: '', live: true });
    }
  }
  return out;
}

/** Draft notes the provider signed with an answer: a question on this stay that closes (done, the answer authenticated
 *  in the note) signs the stay's unsigned drafts at the time it closed. */
export function signedByAnswers(e: EncounterDetail, actions: ActionX[]): Map<string, string> {
  const out = new Map<string, string>();
  const drafts = e.lanes.notes.filter((n) => !n.signed_ts && !(n as Note & { other_encounter?: boolean }).other_encounter);
  if (!drafts.length) return out;
  for (const a of actions) {
    if (a.kind !== 'cdi_query' || a.state !== 'done' || (a.csn && a.csn !== e.csn)) continue;
    const ev = [...a.events].reverse().find((x) => x.state === 'done');
    if (!ev) continue;
    for (const n of drafts) if (!out.has(n.note_id) || ev.ts < out.get(n.note_id)!) out.set(n.note_id, ev.ts);
  }
  return out;
}

/** The headline the server writes for the stay, when it sends one. */
export function servedHeadline(e: EncounterDetail): HeadlinePart[] | null {
  const hl = (e as EncounterDetail & { headline?: { parts?: HeadlinePart[] } }).headline;
  return hl?.parts?.length ? hl.parts : null;
}

/** HCPCS and CPT modifiers by what they say, for a claim's footnote. */
export const MODIFIER_WORDS: Record<string, string> = {
  TH: 'obstetrical treatment or services, prenatal or postpartum', '25': 'a significant, separately identifiable E/M service the same day',
  '59': 'a distinct procedural service', RT: 'right side', LT: 'left side', '51': 'multiple procedures', '80': 'assistant surgeon',
};

/** A finding's evidence thread on the strip: its indicators (and the structured signals built on them), the notes and
 *  recording that state it, and the code it makes, as the marks each lane draws, with the lanes they sit in. */
export function evidenceThread(e: EncounterDetail, rows: CodeRow[], f: Finding): { key: string; lanes: Set<string>; stages: { kind: string; id: string }[][] } {
  const lanes = new Set<string>(['adt', 'notes', 'codes']);
  const marks: { kind: string; id: string }[] = [], said: { kind: string; id: string }[] = [];
  const refs = new Set<string>();
  for (const ev of f.evidence) {
    const ref = String(ev.ref ?? '');
    const m = /^(lab|flowsheet):([a-z0-9_]+)@(.+)$/.exec(ref);
    if (m) {
      refs.add(ref);
      const [, src, id, ts] = m as unknown as [string, string, string, string];
      if (src === 'lab') { marks.push({ kind: 'lab', id: `${id}:${ts}` }); lanes.add(`lab:${id}`); if (/culture/.test(id)) lanes.add('cultures'); }
      else if (id === 'qbl_ml') { marks.push({ kind: 'qbl', id: String(toMs(ts)) }); lanes.add('qbl'); }
      else if (id === 'sbp' || id === 'dbp') { marks.push({ kind: 'vital', id: `bp:${ts}` }); lanes.add('bp'); }
      else if (id === 'cervix_cm') { marks.push({ kind: 'cervix', id: ts }); lanes.add('labor'); }
      else if (id === 'cam_icu') { marks.push({ kind: 'vital', id: `cam:${toMs(ts)}` }); lanes.add('vital:gcs'); }
      else { marks.push({ kind: 'vital', id: `${id}:${ts}` }); lanes.add(`vital:${id}`); }
    }
    if (ev.note_id && (ev.kind === 'provider_statement' || ev.kind === 'unsigned_draft') && !said.some((x) => x.id === ev.note_id)) said.push({ kind: 'note', id: String(ev.note_id) });
    if (ev.kind === 'transcript' && ev.transcript_id && !said.some((x) => x.id === ev.transcript_id)) { said.push({ kind: 'transcript', id: String(ev.transcript_id) }); lanes.add('transcript'); }
  }
  for (const s of e.lanes.signals) {
    if (s.indicators.some((i) => refs.has(i.ref))) { marks.push({ kind: 'signal', id: s.signal_id }); lanes.add('signals'); }
  }
  const codes = rows.filter((r) => r.findingId === f.finding_id).map((r) => ({ kind: 'code', id: r.id }));
  // A thread, not a fan: the first two readings (a signal only when there are none), the first two notes that state it
  // (by when they were signed), and the code
  const when = (x: { kind: string; id: string }) => {
    const n = x.kind === 'note' ? e.lanes.notes.find((y) => y.note_id === x.id) : null;
    return n ? toMs(n.signed_ts ?? n.service_from) : x.kind === 'transcript' ? toMs(e.lanes.transcripts.find((y) => y.transcript_id === x.id)?.turns[0]?.ts ?? e.admit_ts) : 0;
  };
  const readings = marks.filter((m) => m.kind !== 'signal');
  const firstMarks = (readings.length ? readings : marks).slice(0, 2);
  const firstSaid = [...said].sort((p, q) => when(p) - when(q)).slice(0, 2);
  return { key: f.finding_id, lanes, stages: [firstMarks, firstSaid, codes].filter((x) => x.length) };
}

/** "MCC excluded with principal A41.9 (CC exclusion list, FY2027 Table 6K)" → "MCC, excluded with A41.9". */
export function shortExclusion(note: string): string {
  const m = /^(MCC|CC) excluded with principal (\S+)/.exec(note);
  return m ? `${m[1]}, excluded with ${m[2]}` : note;
}
