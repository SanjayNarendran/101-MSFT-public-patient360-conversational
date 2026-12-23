// Shapes of the app server's JSON (apps/coding/SPEC.md sections 3, 5 and 5.2). Section 5.2's payloads are typed field for
// field; fields may be added on the server, never renamed. Times are ISO strings in local time ("2026-11-02T22:15:00"),
// money is dollars as numbers, codes carry no dots.

import type { HeadlinePart, ReceiptRef, Tone } from '../kit/headline';
import type { NumberFormat } from '../kit/format';

export type Iso = string;
export type Direction = 'up' | 'down' | 'neutral';

// Shared vocabularies (SPEC 3) ----------------------------------------------------------------------------------------

export type ModuleKey = 'inpatient' | 'denials' | 'quality' | 'status' | 'emergency' | 'profee' | 'outpatient' | 'hcc' | 'births' | 'crossrecord';
export type Setting = 'inpatient' | 'observation' | 'emergency' | 'outpatient_surgery' | 'clinic' | 'obstetric_inpatient' | 'newborn';
export type Template = 'sepsis' | 'respiratory' | 'heart_failure' | 'surgery' | 'emergency' | 'clinic' | 'births' | 'newborn' | 'generic';
export type PayerKind = 'medicare' | 'medicare_advantage' | 'medicaid_ffs' | 'medicaid_plan' | 'commercial' | 'self_pay';
export type FindingType =
  | 'missing_documentation' | 'documented_not_coded' | 'coded_unsupported' | 'too_vague' | 'sequencing' | 'poa'
  | 'invalid_for_date' | 'invalid_for_setting' | 'edit_failure' | 'record_mismatch' | 'status' | 'level' | 'hcc_gap' | 'query_open';
export type RecordKind = 'facility_claim' | 'pro_claim' | 'ecqm' | 'psi_hac' | 'risk_model' | 'birth_certificate' | 'problem_list' | 'state_file' | 'hcc' | 'registry';
export type ActionKind =
  | 'cdi_query' | 'coding_change' | 'claim_hold' | 'replacement_claim' | 'void_claim' | 'appeal' | 'charge_correction'
  | 'quality_fix' | 'birth_certificate_correction' | 'problem_list_add';
export type ActionState = 'drafted' | 'approved' | 'submitted' | 'acknowledged' | 'rejected' | 'retrying' | 'done' | 'withdrawn' | 'reversed';
export type ActionTier = 'auto' | 'approve' | 'escalate';
export type ActionVerb = 'approve' | 'withdraw' | 'submit' | 'retry' | 'reverse';
export type FindingStatus = 'open' | 'in_progress' | 'resolved' | 'dismissed';
export type Confidence = 'high' | 'medium' | 'low';
export type Assertion = 'present' | 'absent' | 'possible' | 'historical' | 'family';
export type Poa = 'Y' | 'N' | 'U' | 'W' | '1';
export type NoteKind = 'hp' | 'progress' | 'consult' | 'op' | 'procedure' | 'discharge' | 'ed' | 'clinic' | 'delivery' | 'anesthesia' | 'nursing' | 'dietitian' | 'addendum';
export type VersionFamily =
  | 'icd10cm' | 'icd10pcs' | 'cpt' | 'hcpcs' | 'msdrg' | 'msdrg_weights' | 'ccmcc' | 'mce' | 'ncci' | 'smm' | 'hcc' | 'elixhauser'
  | 'ecqm' | 'payer_policy' | 'signal_criteria' | 'coding_guideline' | 'pricing' | 'profile';

/** A row in a payload's receipts: the amounts a headline total adds up from (tools/reconcile_check.py checks them). */
export interface Receipt { id: string; amount: number; label?: string; [k: string]: unknown }

export interface Filters { hospital?: string | null; module?: string | null; payer?: string | null; from?: Iso | null; to?: Iso | null }

// GET /api/health -----------------------------------------------------------------------------------------------------

export interface Health { status: string; build_time?: Iso | null; data_freshness?: unknown; [k: string]: unknown }

// GET /api/profile (SPEC 2.1 and 3.2) ----------------------------------------------------------------------------------

/** A real public figure with its source and freshness ("CMS Care Compare · Oct 2026"). */
export interface PublicFigure { value: number | string | null; source: string; date: Iso | string; label?: string; url?: string; [k: string]: unknown }

export interface Hospital {
  hospital_id: string; ccn: string; name: string; short: string; city: string; state: string; lat: number; lon: number;
  beds?: number | null; has_ld?: boolean | null; nicu_level?: number | string | null; trauma?: string | null; emergency?: boolean | null;
  region?: string | null; type?: string | null;
  public?: Record<string, unknown> | null;
  [k: string]: unknown;
}

export interface Payer { payer_id: string; name: string; kind: PayerKind; state?: string | null; grouper?: string | null; pricing?: Record<string, unknown> | null; [k: string]: unknown }

/** timezone: the IANA zone of the system's wall-clock times (ccc/paths.py TIMEZONE); the app assumes America/New_York
 *  when the profile doesn't say. */
export interface SystemInfo {
  system_id: string; name: string; short?: string; states?: string[]; regions?: { region_id: string; name: string }[]; timezone?: string;
  [k: string]: unknown;
}

export interface Profile {
  system: SystemInfo;
  hospitals: Hospital[];
  payers: Payer[];
  service_lines?: string[];
  /** Other system profiles the server can switch to. */
  profiles?: { profile_id: string; name: string }[];
  [k: string]: unknown;
}

// GET /api/headline?module= ---------------------------------------------------------------------------------------------

/** A KPI as P0 serves it (headlines and module pages): format count, dollars, percent or days; receipts as {id, amount}
 *  or {id, count} rows with their total beside them (amount, count or total); a rate may carry a comparison. */
export interface Kpi {
  key?: string; label: string; value: number | null; format?: NumberFormat; tone?: Tone; unit?: string; note?: string;
  receipts?: (string | ReceiptRef)[]; amount?: number; count?: number; total?: number; tag?: string;
  [k: string]: unknown;
}

export interface Headline {
  module?: ModuleKey | 'system' | null;
  eyebrow?: string;
  /** The sentence: plain strings and numbers ({ value, format, tone, receipts }). */
  parts: HeadlinePart[];
  tags?: string[];
  lede?: string;
  kpis?: Kpi[];
  receipts?: Receipt[];
  as_of?: Iso;
  [k: string]: unknown;
}

// GET /api/river?measure=count|dollars|quality (SPEC 5.2) ----------------------------------------------------------------

export type RiverMeasure = 'count' | 'dollars' | 'quality';
export type RiverStage = 'setting' | 'evidence' | 'documented' | 'coded' | 'reported' | 'leak';
export interface RiverNode { id: string; label: string; stage: RiverStage; value: number; [k: string]: unknown }
export interface RiverLink { source: string; target: string; value: number; direction: Direction; [k: string]: unknown }
export interface River {
  measure: RiverMeasure;
  window: { from: Iso; to: Iso };
  nodes: RiverNode[];
  links: RiverLink[];
  headline: { parts: HeadlinePart[]; [k: string]: unknown };
  receipts: Receipt[];
  [k: string]: unknown;
}

// GET /api/encounter/{csn} (SPEC 5.2) ---------------------------------------------------------------------------------

export interface Band { from: number | null; to: number | null; kind: string; label: string }
export interface VitalSeries { measure: string; label: string; unit: string; points: { ts: Iso; value: number }[]; bands: Band[] }
export interface LabPoint { ts: Iso; value: number | null; flag?: string | null; text?: string | null }
export interface LabSeries { test: string; label: string; unit: string; points: LabPoint[]; thresholds: { value: number; label: string }[] }
export interface MedGiven { ts: Iso; drug: string; dose: string; unit: string; route: string; group: string }
export interface OrderRow { ts: Iso; kind: string; detail: string }
export interface NoteSpan { span_id: string; start: number; end: number; text: string; assertion: Assertion; finding_ids: string[] }
export interface Note {
  note_id: string; kind: NoteKind; author: string; service_from: Iso; signed_ts: Iso | null; title: string; text: string; spans: NoteSpan[];
}
export interface TranscriptTurn { ts: Iso; speaker: string; role: string; text: string; span_ids: string[] }
export interface Transcript { transcript_id: string; ts_start: Iso; ts_end: Iso; turns: TranscriptTurn[] }
export interface Signal {
  signal_id: string; ts: Iso; rule_id: string; version: string; label: string; detail: string; indicators: { ref: string; value: string }[];
}
export interface LaborDay { date: Iso; level: 'straightforward' | 'complex' | string; code_2027: string; reason: string }
export interface Labor {
  cervix: { ts: Iso; cm: number }[];
  station: { ts: Iso; value: number }[];
  qbl: { ts: Iso; ml: number }[];
  delivery_ts: Iso;
  calendar_days: LaborDay[];
}
export interface Lanes {
  vitals: VitalSeries[]; labs: LabSeries[]; meds: MedGiven[]; orders: OrderRow[]; notes: Note[]; transcripts: Transcript[];
  signals: Signal[]; labor: Labor | null;
}

export interface FinalCode { code: string; label: string; poa: Poa | null; line: number; cc_mcc: 'CC' | 'MCC' | null }
export interface PathACode { code: string; label: string; span_ids: string[]; assertion: Assertion }
export interface PathBIndicator { indicator: string; label: string; signal_ids: string[] }
export interface SuggestedCode { code: string; label: string; action: 'add' | 'remove' | 'replace' | string; from_code: string | null; finding_id: string; appears_ts: Iso }
export interface Codes { final: FinalCode[]; path_a: PathACode[]; path_b: PathBIndicator[]; suggested: SuggestedCode[] }

export interface DrgResult { drg: string; title: string; weight: number; price: number; version_id: string }
export interface DrgBlock { as_billed: DrgResult; recomputed: DrgResult; payer_method: string; steps: { code: string; effect: string }[] }

export interface RecordItem { field: string; value_record: string; value_evidence: string; finding_id: string }
export interface RecordCompare { record: RecordKind; label: string; status: 'agree' | 'differ' | string; items: RecordItem[] }

export interface RuleVersionRef { rule_id: string; version: string; version_id: string; citation: string }
/** A pointer to the evidence behind a finding: a note span, a signal, a lab or flowsheet row, a transcript turn. */
export interface EvidenceRef { kind?: string; ref?: string; label?: string; [k: string]: unknown }

export interface Finding {
  finding_id: string; type: FindingType; record: RecordKind; module: ModuleKey; summary: string;
  code_from: string | null; code_to: string | null; direction: Direction; dollars_delta: number | null; confidence: Confidence;
  evidence: EvidenceRef[]; rule_versions: RuleVersionRef[]; status: FindingStatus; action_ids: string[];
  [k: string]: unknown;
}

export interface ActionEvent { ts: Iso; state: ActionState; detail: Record<string, unknown> }
export interface Action {
  action_id: string; kind: ActionKind; tier: ActionTier; state: ActionState; target_system: string; summary: string;
  payload: Record<string, unknown>; receipt: Record<string, unknown>; events: ActionEvent[];
  [k: string]: unknown;
}

export interface SelectedVersion {
  family: VersionFamily; version_id: string; label: string; valid_from: Iso; valid_to: Iso | null; recorded_at: Iso; deployed_on: Iso | null;
}
export interface VersionsBlock { mode: 'reproduce' | 'reprice'; as_of: Iso; service_date: Iso; selected: SelectedVersion[] }

export interface EncounterDetail {
  csn: string; case_id: string | null; setting: Setting; template: Template;
  patient: { pat_id: string; name: string; sex: string; age: number; mrn: string };
  hospital: { hospital_id: string; name: string; short: string };
  payer: { payer_id: string; name: string; kind: PayerKind };
  attending: { prov_id: string; name: string; specialty: string };
  admit_ts: Iso; discharge_ts: Iso | null; now_ts: Iso; tags: string[];
  lanes: Lanes;
  codes: Codes;
  drg: DrgBlock;
  records: RecordCompare[];
  findings: Finding[];
  actions: Action[];
  versions: VersionsBlock;
  links: { mother_csn: string | null; baby_csn: string | null; episode_id: string | null };
  receipts: Receipt[];
  [k: string]: unknown;
}

export interface ReplayOptions { as_of?: Iso; mode?: 'reproduce' | 'reprice'; version?: string }

// Lists (SPEC 5) -----------------------------------------------------------------------------------------------------------

/** GET /api/encounters: one row per encounter with its finding counts (SPEC 3.3 columns plus counts). */
export interface EncounterRow {
  csn: string; hospital_id?: string; setting?: Setting; template?: Template; service_line?: string; admit_ts?: Iso; discharge_ts?: Iso | null;
  payer_id?: string; case_id?: string | null; status?: string; findings?: number; dollars_delta?: number | null;
  [k: string]: unknown;
}

// Rules and versions (SPEC 3.1) -------------------------------------------------------------------------------------------

export interface Version {
  version_id: string; family: VersionFamily; label: string; valid_from: Iso; valid_to: Iso | null; published_on: Iso | null;
  recorded_at: Iso; superseded_at: Iso | null; approved_on: Iso | null; deployed_on: Iso | null; source_url?: string | null;
  source_sha256?: string | null; notes?: string | null;
  [k: string]: unknown;
}
export interface RuleVersion {
  rule_id: string; version: string; version_id: string; status: 'draft' | 'approved' | 'live' | 'retired'; precedence: number;
  body: unknown; change_note: string | null; approved_by: string | null;
  [k: string]: unknown;
}
export interface Rule {
  rule_id: string; kind: 'signal' | 'coding' | 'setting' | 'edit' | 'payer_policy' | 'quality' | 'pricing' | 'query_template';
  module: string; title: string; owner: string; citation: string; versions?: RuleVersion[];
  [k: string]: unknown;
}

// Change watch (SPEC 3.6) ---------------------------------------------------------------------------------------------------

export type ChangeKind = 'final' | 'proposed' | 'correction' | 'bulletin' | 'guidance' | 'meeting' | 'expected';
export type ChangeStatus = 'detected' | 'needs_review' | 'confirmed' | 'dismissed';
export type Affects = 'F' | 'P' | 'Q' | 'V' | 'Y' | 'C';
export type SourceFamily = 'federal' | 'code_sets' | 'quality' | 'state' | 'payers' | 'clinical' | 'internal';

export interface CwItem {
  item_id: string; source_id: string; title: string; kind: ChangeKind; published_on: Iso | null; effective_on: Iso | null;
  comment_close_on: Iso | null; status: ChangeStatus; affects: Affects[]; modules: string[]; summary: string; quote: string | null;
  url: string | null; detected_ts: Iso; reviewed_by: string | null; lifecycle_id: string | null; impact: Record<string, unknown> | null;
  readiness: Record<string, unknown> | null; read_by: 'parser' | 'llm';
  [k: string]: unknown;
}

export interface CwSource {
  source_id: string; name: string; family: SourceFamily; method: 'api' | 'sitemap' | 'file' | 'rss' | 'json_index' | 'page' | 'email';
  url: string; cadence_minutes: number; last_checked_ts: Iso | null; last_status: 'ok' | 'no_change' | 'failed' | 'skipped' | null;
  last_error: string | null; next_check_ts: Iso | null; etag?: string | null; last_modified?: string | null; polling_allowed: boolean;
  [k: string]: unknown;
}

export interface Changes { from: Iso | null; to: Iso | null; items: CwItem[]; [k: string]: unknown }

// The event stream: GET /api/stream (SPEC 5.2) ------------------------------------------------------------------------------

/** An action event. The server adds the action's kind, tier, encounter and veto window, `new: true` for an action the
 * agent just drafted, and (in a verb's answer) the whole action. */
export interface ActionEventMessage {
  action_id: string; state: ActionState; ts: Iso; detail: Record<string, unknown>;
  kind?: ActionKind; tier?: ActionTier; csn?: string | null; veto_until?: Iso | null; new?: boolean; action?: Action;
}
/** Approval or Auto: GET and POST /api/mode, and the stream's `mode` event. */
export type AgentMode = 'approval' | 'auto';
/** GET /api/actions: a page of the board (at most 200 rows, in drawing order) with the whole board's counts. */
export interface ActionBoard { items: Action[]; total: number; summary: { by_state: Partial<Record<ActionState, number>>; [k: string]: unknown } }
export interface ModeInfo { mode: AgentMode; pace?: string; veto_seconds?: Record<string, number>; [k: string]: unknown }
export interface StreamEvents {
  action: ActionEventMessage;
  change: CwItem;
  source: CwSource;
  finding: Finding;
  mode: { mode: AgentMode; previous?: AgentMode; by?: string; ts?: Iso };
  heartbeat: { ts?: Iso; [k: string]: unknown };
}
export type StreamEventName = keyof StreamEvents;

// Other endpoints, typed loosely until their owners settle them -----------------------------------------------------------

export type ModulePage = Record<string, unknown> & { module?: ModuleKey; headline?: Headline };
export type Accuracy = Record<string, unknown>;
export type Briefing = Record<string, unknown> & { beats?: unknown[] };
export type RuleDiff = Record<string, unknown>;
export type RuleImpact = Record<string, unknown>;
