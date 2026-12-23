/**
 * Patient 360's data layer, shared by the Rayfin Functions (T-SQL on the Patient360 lakehouse's SQL endpoint) and
 * local mode (DuckDB over data/generated/p360, see local/api.ts). Both run the same SQL text: local mode attaches
 * DuckDB catalogs with the Fabric item names (Bronze_Clarity.dbo.PATIENT, Bronze_PACS.pacs.Study, ...), so only
 * the dialect helpers below differ. The bundle a patient page receives is assembled here too, so both back ends
 * return identical shapes.
 *
 * No imports: the functions compile this with Node16 resolution and the browser bundles it with Vite.
 */

/* ================================================================== types */

export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;
export type Dialect = 'tsql' | 'duckdb';

/** Where data is read from. Each is a Fabric item (or a folder of one) and, locally, a DuckDB catalog. */
export type SourceId =
  | 'clarity'
  | 'pacs'
  | 'archive'
  | 'documents'
  | 'p360'
  | 'oncology'
  | 'genomics'
  | 'research_imaging'
  | 'requests'
  | 'omop';
/** The silos of the oncology research data imported from the reference app (TCGA patients). */
export type Silo = 'clinical' | 'genomics' | 'imaging';

export type QueryTrace = { id: string; sources: SourceId[]; tables: string[]; rows: number; ms: number };
export type Provenance = {
  workspace: string;
  endpoint: string;
  database: string;
  queries: QueryTrace[];
  totalMs: number;
  showcaseSql: string;
  servedAt: string;
};
/** A read-only link to a folder or file in an item's Files area: `${baseUrl}/${path}?${query}`. */
export type FileAccess = {
  baseUrl: string;
  query: string;
  expiresOn: string;
  scope: string;
  source: SourceId;
  error?: string;
};

export type Names = {
  clarity: string;
  pacs: string;
  archive: string;
  documents: string;
  p360: string;
  oncology: string;
  genomics: string;
  researchImaging: string;
  /** The cohort data requests (i2b2 CRC store, a Fabric SQL database) and the OMOP layer that maps their patients. */
  requests: string;
  omop: string;
};

/** Item names in the workspace (config/settings.env). The functions' config block can override them. */
export const DEFAULT_NAMES: Names = {
  clarity: 'Bronze_Clarity',
  pacs: 'Bronze_PACS',
  archive: 'Bronze_ImagingArchive',
  documents: 'Bronze_ClinicalDocuments',
  p360: 'Patient360',
  oncology: 'Bronze_Oncology_Clinical',
  genomics: 'Bronze_Oncology_Genomics',
  researchImaging: 'Bronze_Oncology_Imaging',
  requests: 'Cohort_Requests',
  omop: 'Silver_OMOP',
};

export const SOURCE_INFO: Record<SourceId, { label: string; system: string; colour: string }> = {
  clarity: { label: 'Epic Clarity', system: 'Delta tables in a lakehouse', colour: 'var(--c-clin)' },
  pacs: { label: 'PACS index', system: 'Fabric SQL database', colour: 'var(--c-rad)' },
  archive: { label: 'Imaging archive', system: 'DICOM files in OneLake', colour: 'var(--c-rad)' },
  documents: { label: 'Clinical documents', system: 'Lakehouse: text, scanned PDFs, facts', colour: 'var(--ink-2)' },
  p360: { label: 'Patient 360', system: 'Lakehouse: patient index and viewer files', colour: 'var(--accent)' },
  oncology: { label: 'Oncology registry', system: 'Lakehouse: TCGA clinical records', colour: 'var(--c-clin)' },
  genomics: { label: 'Tumour genomics', system: 'Lakehouse: TCGA sequencing', colour: 'var(--c-gen)' },
  research_imaging: { label: 'Research imaging', system: 'Lakehouse: slides and volumes', colour: 'var(--c-path)' },
  requests: { label: 'Data requests', system: 'Fabric SQL database: i2b2 queries and requests', colour: 'var(--ink-2)' },
  omop: { label: 'OMOP (Silver)', system: 'Lakehouse: the i2b2 patient mapping', colour: 'var(--ink-2)' },
};

export type PatientSource = 'epic' | 'research';

/** One row of the patient list (the index joined live to Clarity, PACS and the documents). */
export type PatientListRow = Row;

export type SearchRequest = {
  q?: string;
  /** Any of: ct, nodules, mri, xray, slide, scanned, genome */
  has?: string[];
  cancer?: string;
  sex?: string;
  ageMin?: number;
  ageMax?: number;
  vital?: 'living' | 'deceased';
  demo?: boolean;
  source?: PatientSource;
  /** Exactly these patients (Ask's patient cards). */
  ids?: string[];
  /** The patients of an approved or delivered data request (its QUERY_MASTER_ID). */
  request?: number;
  offset?: number;
  limit?: number;
};
export type SearchResult = { patients: PatientListRow[]; total: number; offset: number; limit: number; provenance: Provenance };

export type PatientBundle = {
  source: PatientSource;
  patient: Row;
  /** The patient's row in the Patient 360 index (counts, what is online, demo order). */
  index: Row | null;
  header: Row;
  diagnoses: Row[];
  treatments: Row[];
  followUps: Row[];
  biomarkers: Row[];
  observations: Row[];
  encounters: Row[];
  conditions: Row[];
  medications: Row[];
  immunizations: Row[];
  allergies: Row[];
  procedures: Row[];
  careplans: Row[];
  report: { text: string; pdfPath: string | null; pdfBytes: number | null; gdcFileId: string | null; source: string | null };
  summary: Row | null;
  profile: Row | null;
  drivers: Row[];
  mutationMap: { chromosomes: string[]; positions: number[]; types: number[]; typeNames: string[] };
  mutationCounts: Row[];
  segments: Row[];
  copyNumber: Row[];
  expression: Row[];
  immuneCells: Row[];
  reference: Row[];
  /** Every tumour genome of the patient, one per sequenced tumour (an Epic patient can have two or three). The flat
   * fields above (profile to reference) are the first one's. */
  genomes: Genome[];
  slide: Row | null;
  slides: Row[];
  radiologyStudies: Row[];
  radiologySeries: Row[];
  /** Every study in the PACS index, online or archived offline. */
  studies: Row[];
  nodules: Row[];
  documents: Row[];
  /** Diagnoses recorded at each visit (Clarity PAT_ENC_DX). */
  visitDiagnoses: Row[];
  /** Approved and delivered data requests whose cohort includes the patient. */
  cohorts: Row[];
  /** Studies from the imaging demo attached to this demo patient (scripts/30_patient360_showcase.py); `meta_json` is
   * the study in the imaging demo's catalog shape, with paths relative to `folder`. */
  showcase: Row[];
  /** The patient's coding episodes, codes and findings (Simulated; scripts/33_patient360_coding.py), or null. */
  coding: CodingBundle | null;
  access: { slide: FileAccess; radiology: FileAccess; report: FileAccess; documents: FileAccess; archive: FileAccess };
  provenance: Provenance;
};

/* ================================================================== coding (Simulated) */

/**
 * The coding story of a patient: Epic's episodes, encounters, hospital accounts, codes and claims (Clarity), with the
 * coding command center's findings and actions on them (Patient360's p360_coding_* tables, from apps/coding's export).
 * Ids are strings and URL-safe: `/p/<PAT_ID>?tab=coding&e=<finding_id or episode_id>`.
 */
export type CodingBundle = {
  simulated: true;
  /** The engine's run time: the demo's "today". */
  asOf: string | null;
  /** The command center's worklist, `${worklistBase}?f=<finding_id>`. */
  worklistBase: string;
  /** The command center's rules and sources, `${libraryBase}?rule=<rule_id>`. */
  libraryBase: string;
  episodes: CodingEpisode[];
  encounters: CodingEncounter[];
  accounts: CodingAccount[];
  codes: CodingCode[];
  findings: CodingFinding[];
  actions: CodingAction[];
  /** The evidence: every note, transcript, result, administration and order of the episodes' encounters. */
  notes: CodingNote[];
  transcripts: CodingTranscript[];
  labs: CodingResult[];
  vitals: CodingResult[];
  meds: CodingMed[];
  orders: CodingOrder[];
  /** Open findings (the patient list's Code mismatches) and open critical findings (Critical). */
  counts: { open: number; critical: number };
};

export type CodingEpisode = {
  episode_id: string;
  /** Whose episode it is (the mother's, for the newborn's birth stay). */
  pat_id: string;
  title: string;
  /** inpatient | ed_obs | surgery | pregnancy | newborn */
  kind: string;
  /** The coding review's state: Open while any finding is open, Reviewed when none is. */
  status: string | null;
  /** Epic's (EPISODE.STATUS_C): Active, or Resolved once the episode has ended. */
  clinical_status?: string | null;
  start: string | null;
  /** Null while the episode is open (a pregnancy stays active through its postpartum care). */
  end: string | null;
  summary: string | null;
  /** The episode's next planned visit, in plain words ("Postpartum visit planned 20 Jan 2027"), its date and CSN; only
   * on the record of the patient whose episode it is. */
  next_visit?: string | null;
  next_visit_date?: string | null;
  next_visit_csn?: string | null;
  /** This patient's encounters in the episode, in date order. */
  csns: string[];
  hars: string[];
  open_findings: number;
  critical_findings: number;
  payment_effect: number | null;
  /** The other patient of a pregnancy episode: the newborn from the mother's record, the mother from the newborn's. */
  linked: { pat_id: string; name: string | null; relation: 'mother' | 'newborn'; episode_id: string | null; csns: string[] } | null;
  /** What is billed for the episode as a whole, apart from any one encounter: Alyssa's global maternity package (59510),
   * billed once after the postpartum visit. note is sourced (source), or null. */
  items?: CodingEpisodeItem[];
};

export type CodingEpisodeItem = {
  code: string;
  label: string;
  claim_id: string | null;
  status: string;
  note: string | null;
  source: { label: string; url: string | null } | null;
};

export type CodingEncounter = {
  csn: string;
  episode_id: string;
  har: string | null;
  /** inpatient | ed | observation | clinic | preop | surgery | prenatal | delivery | newborn | postpartum */
  kind: string;
  /** Plain words, e.g. "Inpatient stay". */
  label: string;
  start: string | null;
  end: string | null;
  department: string | null;
  provider: string | null;
  patient_class: string | null;
  seq: number;
  /** How it is billed, in plain words: "Hospital account 7300000005", or "Billed by the physician group on a
   * professional claim; no hospital account". Added after the first version: optional. */
  account_label?: string | null;
  /** inpatient | outpatient */
  setting?: string | null;
  /** completed | planned (a scheduled visit, such as the postpartum follow-up) */
  status?: string | null;
};

export type CodingDrg = { drg: string; title: string | null; weight: number | null; price: number | null; severity: string | null };

/** A DRG the account would group to if the record said more, e.g. "If anemia is documented". */
export type CodingWhatIf = { label: string; drg: string; title: string | null; weight: number | null; price: number | null };

export type CodingClaim = {
  claim_id: string;
  /** 837I (institutional) or 837P (professional) */
  form: string;
  status: string;
  billed_on: string | null;
  total: number | null;
  /** 1 original, 7 replacement, 8 void */
  frequency: string | null;
  original_claim_id: string | null;
  payer: string | null;
  csn: string | null;
  har: string | null;
  from: string | null;
  to: string | null;
  type_of_bill: string | null;
  note: string | null;
  /** What happened to it, from E1's claim and remittance tables; null until it happens (show "Not submitted yet",
   * "Not accepted yet", "No remittance yet"). submitted is billed_on; payer_claim_id is the payer's claim control
   * number (277CA or 835); rejection_reason is a 277CA rejection and denial_reason an 835 denial, in plain words. */
  payer_claim_id?: string | null;
  submitted?: string | null;
  accepted?: string | null;
  rejection_reason?: string | null;
  paid_on?: string | null;
  paid_amount?: number | null;
  denial_reason?: string | null;
  /** Expected payment for this claim as billed and as the record supports. */
  expected_billed?: number | null;
  expected_supported?: number | null;
  /** Every encounter the claim covers (C5-837P-01: the first prenatal visit and the delivery). */
  csns?: string[];
  /** Its history: 837 submitted, 999 accepted, 277CA accepted or rejected, 835 paid or denied. */
  history?: { ts: string | null; event: string; source: string | null; note: string | null }[];
  /** The 835 remittances posted to it, with the allowed amount and adjustments. */
  remittances?: CodingRemit[];
  /** 'episode' for a claim that bills the episode as a whole (the global maternity package), with scope_note. */
  scope?: string | null;
  scope_note?: string | null;
};

export type CodingRemit = {
  remit_id: string;
  payer_claim_number: string | null;
  paid_on: string | null;
  charged: number | null;
  allowed: number | null;
  paid: number | null;
  patient_responsibility: number | null;
  /** The adjustments (CARC) and remarks (RARC), in plain words with their codes. */
  adjustments: string | null;
  remarks: string | null;
  denial_category: string | null;
  note: string | null;
};

export type CodingAccount = {
  /** The HAR of a hospital account; the first claim's id of a professional claim; `PB-<CSN>` for an encounter's
   * professional charges that are not on a claim yet (claims is empty). */
  account_id: string;
  har: string | null;
  episode_id: string | null;
  kind: 'hospital' | 'professional';
  label: string;
  payer: string | null;
  payer_kind: string | null;
  csns: string[];
  claims: CodingClaim[];
  /** provisional: the DRG can still move (an open query, unsigned documentation), said in plain words in note. */
  drg: {
    billed: CodingDrg | null;
    supported: CodingDrg | null;
    provisional?: boolean;
    note?: string | null;
    what_if?: CodingWhatIf[];
  } | null;
  /** recovery: what the payer takes back or adds, after its share (Bret's claim: -$140.09 of the -$175.11 allowed). */
  payment: {
    billed: number | null;
    supported: number | null;
    effect: number | null;
    note: string | null;
    recovery?: number | null;
    recovery_note?: string | null;
  } | null;
  total_charges: number | null;
  billing_status: string | null;
  /** 'episode' for an account billed for the episode as a whole (the global maternity package), with scope_note. */
  scope?: string | null;
  scope_note?: string | null;
};

/** One code on one record. assigned && supported: they agree; assigned only: billed without support; supported only: missed. */
export type CodingCode = {
  csn: string | null;
  har: string | null;
  claim_id: string | null;
  record: 'hospital' | 'professional';
  /** icd10cm | icd10pcs | cpt | hcpcs */
  family: string;
  /** Display form: A41.9, 0VBN4ZZ, 99285. */
  code: string;
  /** Plain words (never the AMA's CPT descriptors). */
  label: string;
  /** principal | secondary | procedure | em */
  role: string | null;
  line: number | null;
  poa: string | null;
  poa_supported: string | null;
  cc_mcc: string | null;
  hcc: string | null;
  assigned: boolean;
  supported: boolean;
  finding_id: string | null;
  modifiers: string | null;
  units: number | null;
  date: string | null;
  /** A professional line that isn't on a claim yet, in plain words: "Pending signature" (the visit's note isn't signed)
   * or "Pended, not on a claim yet". Show it instead of Yes or No. Null when the line is simply on a claim or not. */
  claim_state?: string | null;
  /** The code's part in the DRG or the outpatient claim: principal | first_listed | secondary | cc | mcc | excluded */
  drg_role?: string | null;
  /** e.g. "Excluded as an MCC with principal A41.9" */
  drg_role_note?: string | null;
  /** A professional service line's diagnoses (its pointers), in display form. */
  dx?: string[];
  /** flagged | pending | review (a level the coder decides: show "Coder review", not "Not supported"), with line_note
   * saying why ("Pending until the postpartum visit"). */
  line_status?: string | null;
  line_note?: string | null;
  /** The Epic charge (ARPB_TRANSACTIONS or HSP_TRANSACTIONS TX_ID) the line is, when there is one. */
  tx_id?: string | null;
  /** The line's stable id (k-<csn>-<record>-<code>[-<tx_id>]): the claim builder's add list and a claim line's link back. */
  code_row_id?: string | null;
  /** On a claim now, whatever the claim's status, and its place there ("Diagnosis 1 (principal)", "Lines 2 and 3").
   * A professional diagnosis is on the claims of the service lines that point to it: claim_id lists them comma-separated,
   * and claim_ids is the same list split. */
  on_claim?: boolean | null;
  claim_ids?: string[];
  claim_ref?: string | null;
  /** Why the record supports the line, in one plain sentence, and how that was found; null when it doesn't. */
  support_summary?: string | null;
  support_found_by?: CodingFoundBy | null;
  /** The evidence and rules the line rests on (p360_coding_code_citation), in the export's order. */
  citations?: CodingCitation[];
  /** For a line not on a claim: whether it can go on one now and, if not, why; blocked_by is the query (finding id)
   * it waits for. A candidate line (what an open query's answer would add) is neither billed nor supported yet, with
   * can_add false and blocked_by set. */
  can_add?: boolean | null;
  can_add_reason?: string | null;
  blocked_by?: string | null;
  /** The line's issues (finding_id is the first) and what accepting each does to the claim, in the same order;
   * change_kind is the first that changes the claim, else 'none'. */
  finding_ids?: string[];
  change_kinds?: CodingChangeKind[];
  change_kind?: CodingChangeKind | null;
  /** dx | px | service | revenue, and where Epic holds the line: account_dx:<har>#<line>, account_px:…, account_lines:…,
   * pro_charge:<charge>[#dx<n>], or finding:<finding_id> for a line only the finding names. A revenue line is an account
   * charge with no CPT or HCPCS code (family 'revenue', code the revenue code): there is no code to check, so it has no
   * support or citations, reads as supported, and line_note says what the charge rests on. */
  kind?: string | null;
  source_ref?: string | null;
  /** Its place in the order the record supports (the claim's sequence after the line's changes); line is the billed one. */
  seq_supported?: number | null;
  /** An anesthesia service line's minutes (the charge's time, priced as base units plus minutes / 15). */
  anesthesia_minutes?: number | null;
  /** A professional service line's place of service (11 office, 21 inpatient, 22 outpatient hospital, 23 emergency). */
  place_of_service?: string | null;
  /** A hospital service or revenue line's revenue code. */
  revenue_code?: string | null;
  /** A professional service line's diagnoses (their code_row_ids, in pointer order), and a professional diagnosis's
   * service lines. */
  dx_row_ids?: string[];
  service_row_ids?: string[];
};

export type CodingChangeKind = 'add' | 'remove' | 'replace' | 'poa' | 'resequence' | 'modifier' | 'none';

export type CodingCodeRef = { code: string; label: string; poa?: string | null };

/** What a finding or a code line rests on. Notes: a character span of the note's text; transcripts: a turn (on a code
 * line a clinical indicator only, never the support); results: a row with its time. */
export type CodingCitation = {
  /** guideline | payer_policy | cms_rule | vital_records | quality_measure | note | transcript | lab | vital | med | order |
   * claim | record | other */
  kind: string;
  label: string;
  detail: string | null;
  url: string | null;
  /** A rule's page in the command center's rule library (url is its published source). */
  library_url?: string | null;
  rule_id: string | null;
  rule_version: string | null;
  note_id: string | null;
  start: number | null;
  end: number | null;
  quote: string | null;
  transcript_id: string | null;
  turn: number | null;
  /** labs `<ORDER_PROC_ID>-<LINE>`, vitals `<FSD_ID>-<LINE>`, meds `<ORDER_MED_ID>-<LINE>`, orders `<ORDER_PROC_ID>` */
  result_id: string | null;
  ts: string | null;
  value: string | null;
};

export type CodingFinding = {
  finding_id: string;
  pat_id: string;
  episode_id: string | null;
  csn: string | null;
  har: string | null;
  claim_id: string | null;
  record: string | null;
  kind: string;
  kind_label: string;
  /** One plain line. */
  summary: string;
  /** Why the system thinks so, in plain words. */
  why: string;
  /** Why it is pressing, kept apart from critical_reasons, e.g. "The claim is set to go out tonight", and its short
   * label ("Goes out tonight"). */
  urgency?: string | null;
  urgency_label?: string | null;
  is_inpatient?: boolean | null;
  /** What the payer takes back or adds after its share, with the plain reason. */
  recovery?: number | null;
  recovery_note?: string | null;
  /** The short "what" of a finding not tied to a code line, e.g. "Query: kidney function". */
  topic?: string | null;
  /** For a finding about a value rather than a code (the OB history's parity): what the record says and what it should. */
  value_coded?: string | null;
  value_supported?: string | null;
  /** A level the coder decides (kind 'level_review'): the code if the decision making is high, and if moderate. */
  review?: { if_high: string | null; if_moderate: string | null } | null;
  /** What accepting it does to the claim ('none' for a question or a record fix). */
  change_kind?: CodingChangeKind | null;
  /** For a question raised by the visit's recording: what the signed note says about it, in one plain line ("Former
   * smoker"), and the signed notes that were read and say nothing about it (note_ids, named from coding.notes). */
  note_says?: string | null;
  notes_searched?: string[] | null;
  coded: CodingCodeRef[];
  supported: CodingCodeRef[];
  critical: boolean;
  /** Plain reasons, e.g. "Changes payment". */
  critical_reasons: string[];
  payment_delta: number | null;
  at_risk: number | null;
  payment_note: string | null;
  from_drg: string | null;
  to_drg: string | null;
  quality: string | null;
  deadline: string | null;
  status: string;
  status_label: string;
  is_open: boolean;
  confidence: string | null;
  /** The Epic action that resolves it, in plain words. */
  epic_action: string | null;
  /** How it was found and what it rests on. */
  found_by: CodingFoundBy | null;
  /** The account or claim it is on, in plain words (as the encounter's account_label). */
  account_label?: string | null;
  citations: CodingCitation[];
  action_ids: string[];
  p360_url: string | null;
  ccc_url: string | null;
};

export type CodingFoundBy = {
  /** rules (structured data, edits, grouping or a payer policy) | ai_reader+rules (the AI reader quoted the provider's
   * words and the rules engine coded them) | indicator (labs or vitals that only start a query) | curated (a hand-made
   * link from the curated evidence table, where the linker couldn't find it) */
  path: string;
  /** The reader model, when the AI reader was involved. */
  model: string | null;
  prompt_version: string | null;
  /** url is the rule's published source; library_url its page in the command center's rule library. */
  rules: { rule_id: string; version: string | null; title: string | null; url: string | null; library_url?: string | null }[];
  /** The checks it passed, e.g. "quote matches the signed note word for word". */
  checks: string[];
  /** What matched, e.g. the words the reader found. */
  matched?: string[];
  /** One plain line: "How this was found". */
  text: string | null;
};

/** A simulated Epic action (work queue item, In Basket query, claim edit, quality or birth-certificate fix). The
 * snapshot from the export; the command center's API (/ccc-api/actions) has the live state. */
export type CodingAction = {
  action_id: string;
  finding_id: string | null;
  finding_ids: string[];
  pat_id: string;
  episode_id: string | null;
  csn: string | null;
  har: string | null;
  claim_id: string | null;
  kind: string;
  kind_label: string;
  title: string;
  summary: string | null;
  target: string | null;
  state: string;
  state_label: string;
  who: string | null;
  approver_role: string | null;
  tier: string | null;
  dollars: number | null;
  due: string | null;
  drafted: string | null;
  submitted: string | null;
  updated: string | null;
  ccc_url: string | null;
  /** A query to a physician, as the command center drafted it; text is the whole query as the physician reads it in
   * In Basket (To, Subject, the question, the indicators with their sources and times, the options). */
  query?: {
    title: string | null;
    question: string | null;
    options: string[];
    indicators: { text: string; source: string | null }[];
    to: string | null;
    text: string | null;
  } | null;
  simulated?: boolean;
  /** The due date in plain words and the days left until it, counted to today as the findings count them. */
  due_label?: string | null;
  due_days_left?: number | null;
  /** What happens in Epic, in plain words ("Send an addendum request to the signed document's author through In
   * Basket"), what comes next, and the actions this one waits for. */
  epic_step?: string | null;
  next_step?: string | null;
  depends_on?: string[];
  /** A correction that raises expected payment takes two approvals. label is the plain state, shown beside
   * state_label: "Takes two approvals; a coding supervisor approves second", then "Needs second review" after the first
   * approval, then "Second review done". Null on every other action. The snapshot's; the command center has it live. */
  second_review?: CodingSecondReview | null;
};

export type CodingSecondReview = {
  required: boolean;
  reason: string | null;
  role: string | null;
  first_approval: { by: string | null; ts: string | null; via: string | null; claim_id: string | null } | null;
  done: boolean;
  label: string | null;
};

export type CodingNote = {
  note_id: string;
  /** The same note in the Documents tab (Bronze_ClinicalDocuments). */
  document_id: string | null;
  csn: string;
  title: string;
  kind: string;
  author: string | null;
  author_role: string | null;
  service_from: string | null;
  signed: string | null;
  status: string | null;
  text: string;
};

export type CodingTranscript = {
  transcript_id: string;
  document_id: string | null;
  csn: string;
  title: string;
  start: string | null;
  end: string | null;
  speakers: { id: string; name: string; role: string }[];
  turns: { turn: number; ts: string | null; speaker: string; role: string; text: string }[];
};

export type CodingResult = {
  result_id: string;
  /** Whose record it is from: the patient's, or the mother's when her newborn's finding cites it. */
  pat_id?: string | null;
  csn: string;
  name: string;
  ts: string | null;
  value: number | string | null;
  unit: string | null;
  flag: string | null;
  ref_range: string | null;
};

export type CodingMed = {
  result_id: string;
  pat_id?: string | null;
  csn: string;
  ts: string | null;
  name: string;
  dose: string | null;
  route: string | null;
  action: string | null;
  reason: string | null;
};

export type CodingOrder = { result_id: string; pat_id?: string | null; csn: string; ts: string | null; kind: string; name: string; code: string | null };

export type DocumentText = { document: Row; text: string; facts: Row[]; access: FileAccess; provenance: Provenance };

/** One tumour's genome in the genomics silo, keyed by its TCGA case. */
export type Genome = {
  barcode: string;
  /** The cancer it is compared with in TCGA, e.g. "breast". */
  cancer: string;
  /** Epic patients: the biopsy slide (PACS series) whose TCGA case was sequenced. */
  slideSeriesUid: string | null;
  profile: Row;
  drivers: Row[];
  mutationMap: PatientBundle['mutationMap'];
  mutationCounts: Row[];
  segments: Row[];
  copyNumber: Row[];
  expression: Row[];
  immuneCells: Row[];
  reference: Row[];
};

/** A bundle's flat genome fields (profile to reference) for one genome, or empty. */
export function genomeFields(g: Genome | undefined) {
  if (!g) {
    return {
      profile: null,
      drivers: [],
      mutationMap: { chromosomes: [], positions: [], types: [], typeNames: [] },
      mutationCounts: [],
      segments: [],
      copyNumber: [],
      expression: [],
      immuneCells: [],
      reference: [],
    };
  }
  const { profile, drivers, mutationMap, mutationCounts, segments, copyNumber, expression, immuneCells, reference } = g;
  return { profile, drivers, mutationMap, mutationCounts, segments, copyNumber, expression, immuneCells, reference };
}

/** The bundle as if this genome were the patient's only one (what the genome views read). */
export function withGenome(b: PatientBundle, g: Genome | undefined): PatientBundle {
  return g ? { ...b, ...genomeFields(g) } : b;
}

/** The cancers of the PanCancer Atlas studies the genomes are compared with. */
const STUDY_CANCER: Record<string, string> = {
  brca: 'breast', coadread: 'colorectal', luad: 'lung adenocarcinoma', lusc: 'lung squamous cell', prad: 'prostate',
};

function mutationMap(positions: Row[]): PatientBundle['mutationMap'] {
  const types = [...new Set(positions.map((r) => String(r.mutation_type)))];
  return {
    chromosomes: positions.map((r) => String(r.chromosome)),
    positions: positions.map((r) => Number(r.start_pos)),
    types: positions.map((r) => types.indexOf(String(r.mutation_type))),
    typeNames: types,
  };
}

/* ================================================================== SQL helpers */

export const PATIENT_ID = /^(Z\d{7}|TCGA-[A-Z0-9]{2}-[A-Z0-9]{4})$/;

export function sqlNames(n: Names) {
  return {
    clarity: `${n.clarity}.dbo`,
    pacs: `${n.pacs}.pacs`,
    docs: `${n.documents}.dbo`,
    p360: `${n.p360}.dbo`,
    onc: `${n.oncology}.dbo`,
    gen: `${n.genomics}.dbo`,
    rimg: `${n.researchImaging}.dbo`,
    crc: `${n.requests}.crc`,
    omop: `${n.omop}.dbo`,
  };
}

/**
 * Time columns that can be written as timestamp_ntz (the documents index always is): lakehouse SQL analytics
 * endpoints leave timestamp_ntz columns out. In Fabric they come from companion tables in Patient360 (p360_time_<table>, written
 * by scripts/24_patient360_data.py --fabric, which keeps the same list), joined back under the table's alias, so every
 * query reads the same columns in both back ends.
 */
export const HIDDEN_TIMES = {
  PAT_ENC: { silo: 'clarity', key: ['PAT_ENC_CSN_ID'], times: ['APPT_TIME', 'ENC_CLOSE_TIME'] },
  PAT_ENC_HSP: { silo: 'clarity', key: ['PAT_ENC_CSN_ID'], times: ['HOSP_ADMSN_TIME', 'HOSP_DISCH_TIME'] },
  ORDER_RESULTS: { silo: 'clarity', key: ['ORDER_PROC_ID', 'LINE'], times: ['RESULT_TIME'] },
  IP_FLWSHT_MEAS: { silo: 'clarity', key: ['FSD_ID', 'LINE', 'FLO_MEAS_ID'], times: ['RECORDED_TIME'] },
  ORDER_PROC: { silo: 'clarity', key: ['ORDER_PROC_ID'], times: ['ORDER_INST', 'PROC_START_TIME'] },
  // The coding demo's tables (scripts/33_patient360_coding.py)
  HSP_ACCOUNT: { silo: 'clarity', key: ['HSP_ACCOUNT_ID'], times: ['ADM_DATE_TIME', 'DISCH_DATE_TIME'] },
  MAR_ADMIN_INFO: { silo: 'clarity', key: ['ORDER_MED_ID', 'LINE'], times: ['TAKEN_TIME'] },
  HNO_INFO: { silo: 'clarity', key: ['NOTE_ID'], times: ['DATE_OF_SERVIC_DTTM', 'SIGNED_DTTM'] },
  document_index: { silo: 'docs', key: ['DocumentId'], times: ['ServiceDateTime', 'DocumentDateTime'] },
} as const satisfies Record<string, { silo: 'clarity' | 'docs'; key: readonly string[]; times: readonly string[] }>;

/** A table with its time columns: the table itself, or in T-SQL the table joined to its Patient360 companion. */
export function timed(d: Dialect, n: Names, table: keyof typeof HIDDEN_TIMES): string {
  const s = sqlNames(n);
  const h = HIDDEN_TIMES[table];
  const base = `${s[h.silo]}.${table}`;
  if (d !== 'tsql') return base;
  const on = h.key.map((k) => `t.${k} = b.${k}`).join(' AND ');
  return `(SELECT b.*, ${h.times.map((c) => `t.${c}`).join(', ')} FROM ${base} b LEFT JOIN ${s.p360}.p360_time_${table.toLowerCase()} t ON ${on})`;
}

/** The date-and-time type (TIMESTAMP is rowversion in T-SQL). */
export const datetime = (d: Dialect) => (d === 'tsql' ? 'DATETIME2' : 'TIMESTAMP');

/** A named parameter: @id in T-SQL, $id in DuckDB. */
export const param = (d: Dialect, name: string) => (d === 'tsql' ? `@${name}` : `$${name}`);

/** Paging after ORDER BY. */
export const page = (d: Dialect, offset: number, limit: number) =>
  d === 'tsql' ? `OFFSET ${offset} ROWS FETCH NEXT ${limit} ROWS ONLY` : `LIMIT ${limit} OFFSET ${offset}`;

/** Case-insensitive LIKE. Lakehouse SQL endpoints compare with a binary, case-sensitive collation
 * (Latin1_General_100_BIN2_UTF8), so T-SQL lowers both sides; DuckDB here is set to compare without case. */
export const like = (d: Dialect, expr: string, p: string) => (d === 'tsql' ? `LOWER(${expr}) LIKE LOWER(${p})` : `${expr} LIKE ${p}`);

/** A SQL string literal. */
export const lit = (s: string) => `'${s.replace(/'/g, "''")}'`;

/* ================================================================== the patient list */

const MODALITY_FILTER: Record<string, string> = {
  ct: 'x.ct_online > 0',
  nodules: 'x.nodules > 0',
  mri: 'x.mr_online > 0',
  xray: 'x.xray_online > 0',
  slide: 'x.slides_online > 0',
  scanned: 'x.scanned_documents > 0',
  genome: 'x.has_genome = 1',
};

/**
 * The patient list: filters on the Patient 360 index, then for the page shown, one statement joins Epic
 * (name, MRN, visits), the PACS database (studies online) and the documents lakehouse (documents).
 * Research patients (TCGA) are in the index only.
 */
/** The Epic patients of a data request, only once it is approved or delivered (Cohort Discovery stays counts-only). */
function requestPatientsSql(n: Names, queryMasterId: number) {
  const s = sqlNames(n);
  return `SELECT m.patient_ide FROM ${s.crc}.COHORT_REQUEST r
    JOIN ${s.crc}.QT_PATIENT_SET_COLLECTION ps ON ps.RESULT_INSTANCE_ID = r.PATIENT_SET_RESULT_INSTANCE_ID
    JOIN ${s.omop}.i2b2_patient_mapping m ON m.patient_num = ps.PATIENT_NUM AND m.patient_ide_source = 'EPIC_PAT_ID'
    WHERE r.QUERY_MASTER_ID = ${queryMasterId} AND r.STATUS IN ('APPROVED', 'DELIVERED')`;
}

/** The approved and delivered data requests, newest first, with the size of each cohort. */
export function requestsSql(n: Names): string {
  const s = sqlNames(n);
  return `
SELECT r.QUERY_MASTER_ID AS query_master_id, r.TITLE AS title, r.STATUS AS status, r.DECIDED_AT AS decided_at,
       r.DELIVERED_AT AS delivered_at,
       (SELECT COUNT(*) FROM ${s.crc}.QT_PATIENT_SET_COLLECTION ps WHERE ps.RESULT_INSTANCE_ID = r.PATIENT_SET_RESULT_INSTANCE_ID) AS patients
FROM ${s.crc}.COHORT_REQUEST r                                         -- the cohort requests database
WHERE r.STATUS IN ('APPROVED', 'DELIVERED')
ORDER BY r.QUERY_MASTER_ID DESC`;
}

export function searchSql(d: Dialect, n: Names, r: SearchRequest, coding = true): { where: string; count: string; list: string; params: Record<string, string> } {
  const s = sqlNames(n);
  const params: Record<string, string> = {};
  const where: string[] = [];
  const q = (r.q ?? '').trim();
  if (q) {
    params.q = `%${q.replace(/[%_[\]]/g, '')}%`;
    const p = param(d, 'q');
    where.push(
      `(${[
        'x.display_name', 'x.patient_id', 'x.mrn', 'x.tcga_barcode', 'x.active_conditions', 'x.cancers', 'x.demo_title',
      ].map((c) => like(d, c, p)).join(' OR ')}
        OR EXISTS (SELECT 1 FROM ${s.clarity}.PROBLEM_LIST pl JOIN ${s.clarity}.CLARITY_EDG e ON e.DX_ID = pl.DX_ID
                   WHERE pl.PAT_ID = x.patient_id AND ${like(d, 'e.DX_NAME', p)}))`
    );
  }
  for (const h of r.has ?? []) if (MODALITY_FILTER[h]) where.push(MODALITY_FILTER[h]);
  if (r.cancer) {
    params.cancer = `%${r.cancer}%`;
    where.push(`(${like(d, 'x.cancers', param(d, 'cancer'))} OR ${like(d, 'x.pathology_cohort', param(d, 'cancer'))})`);
  }
  if (r.sex) {
    params.sex = r.sex;
    where.push(`x.sex = ${param(d, 'sex')}`);
  }
  if (typeof r.ageMin === 'number') where.push(`x.age >= ${Math.floor(r.ageMin)}`);
  if (typeof r.ageMax === 'number') where.push(`x.age <= ${Math.floor(r.ageMax)}`);
  if (r.vital === 'living') where.push('x.death_date IS NULL');
  if (r.vital === 'deceased') where.push('x.death_date IS NOT NULL');
  if (r.demo) where.push('x.demo_order IS NOT NULL');
  if (r.source) {
    params.source = r.source;
    where.push(`x.source = ${param(d, 'source')}`);
  }
  if (r.request !== undefined) {
    const qm = Math.floor(Number(r.request));
    where.push(Number.isFinite(qm) && qm > 0 ? `x.patient_id IN (${requestPatientsSql(n, qm)})` : '1 = 0');
  }
  const ids = (r.ids ?? []).filter((x) => PATIENT_ID.test(x)).slice(0, 50);
  if (r.ids) {
    ids.forEach((x, i) => (params[`id${i}`] = x));
    where.push(ids.length ? `x.patient_id IN (${ids.map((_, i) => param(d, `id${i}`)).join(', ')})` : '1 = 0');
  }
  const w = where.length ? `WHERE ${where.join('\n  AND ')}` : '';
  const order = 'ORDER BY CASE WHEN x.demo_order IS NULL THEN 1 ELSE 0 END, x.demo_order, x.online_kinds DESC, x.documents DESC, x.patient_id';
  const offset = Math.max(0, Math.floor(r.offset ?? 0));
  const limit = Math.min(50, Math.max(1, Math.floor(r.limit ?? 10)));
  const list = `
WITH shown AS (
  SELECT x.* FROM ${s.p360}.p360_patient x                          -- Patient 360 index
  ${w}
  ${order}
  ${page(d, offset, limit)}
)
SELECT x.patient_id, x.source, COALESCE(p.PAT_MRN_ID, x.mrn) AS mrn,
       CASE WHEN p.PAT_ID IS NULL THEN x.display_name ELSE CONCAT(p.PAT_FIRST_NAME, ' ', p.PAT_LAST_NAME) END AS display_name,
       x.sex, x.age, x.birth_date, x.death_date, x.active_conditions, x.cancers, x.pathology_cohort, x.tcga_barcode,
       x.ct_online, x.nodules, x.largest_nodule_mm, x.mr_online, x.xray_online, x.slides_online, x.online_kinds,
       x.has_genome, x.scanned_documents, x.demo_order, x.demo_title, x.demo_why,
       x.race, x.cancer_type, x.stage, x.vital_status, x.days_from_diagnosis, x.key_alterations, x.tmb, x.msi_status,
       x.slide_gigapixels, x.scan_series, x.showcase,${coding ? `
       (SELECT COUNT(*) FROM ${s.p360}.p360_coding_finding f                                              -- coding (Simulated)
         WHERE f.pat_id = x.patient_id AND CAST(f.is_open AS INT) = 1) AS code_mismatches,
       (SELECT COUNT(*) FROM ${s.p360}.p360_coding_finding f
         WHERE f.pat_id = x.patient_id AND CAST(f.is_open AS INT) = 1 AND CAST(f.critical AS INT) = 1) AS critical_mismatches,` : ''}
       CASE WHEN x.source = 'research' THEN x.visits ELSE
         (SELECT COUNT(*) FROM ${s.clarity}.PAT_ENC e WHERE e.PAT_ID = x.patient_id) END AS visits,          -- Epic
       (SELECT COUNT(*) FROM ${s.pacs}.Study st JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey
         WHERE pp.PatientID = p.PAT_MRN_ID) + CASE WHEN x.source = 'research' THEN x.studies ELSE 0 END AS studies,  -- PACS
       (SELECT COUNT(*) FROM ${s.pacs}.Study st JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey
         WHERE pp.PatientID = p.PAT_MRN_ID AND st.InstanceAvailability = 'ONLINE')
         + CASE WHEN x.source = 'research' THEN x.studies_online ELSE 0 END AS studies_online,
       (SELECT COUNT(*) FROM ${s.docs}.document_index di WHERE di.PAT_ID = x.patient_id)
         + CASE WHEN x.source = 'research' THEN x.documents ELSE 0 END AS documents                       -- documents lakehouse
FROM shown x
LEFT JOIN ${s.clarity}.PATIENT p ON p.PAT_ID = x.patient_id
${order}`;
  const count = `SELECT COUNT(*) AS n FROM ${s.p360}.p360_patient x ${w}`;
  return { where: w, count, list, params };
}

/* ================================================================== one Epic patient */

export type QueryDef = { id: string; sources: SourceId[]; tables: string[]; sql: string };

export function epicQueries(d: Dialect, n: Names, coding = true): QueryDef[] {
  const s = sqlNames(n);
  const id = param(d, 'id');
  const mrn = param(d, 'mrn');
  const studiesOf = `SELECT st.StudyKey FROM ${s.pacs}.Study st JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey WHERE pp.PatientID = ${mrn}`;
  return [
    {
      id: 'patient',
      sources: ['clarity'],
      tables: ['PATIENT', 'PATIENT_RACE', 'ZC_SEX', 'ZC_ETHNIC_GROUP', 'ZC_MARITAL_STATUS', 'CLARITY_SER'],
      sql: `
SELECT p.PAT_ID AS patient_id, p.PAT_MRN_ID AS mrn, CONCAT(p.PAT_FIRST_NAME, ' ', p.PAT_LAST_NAME) AS display_name,
       p.PAT_NAME AS epic_name, sx.NAME AS sex, p.BIRTH_DATE AS birth_date, p.DEATH_DATE AS death_date,
       zr.NAME AS race, eg.NAME AS ethnicity, ms.NAME AS marital_status, p.CITY AS city, p.STATE AS state,
       p.COUNTY AS county, pcp.PROV_NAME AS pcp, pcp.SPECIALTY AS pcp_specialty
FROM ${s.clarity}.PATIENT p
LEFT JOIN ${s.clarity}.ZC_SEX sx ON sx.RCPT_MEM_SEX_C = p.SEX_C
LEFT JOIN ${s.clarity}.ZC_ETHNIC_GROUP eg ON eg.ETHNIC_GROUP_C = p.ETHNIC_GROUP_C
LEFT JOIN ${s.clarity}.ZC_MARITAL_STATUS ms ON ms.MARITAL_STATUS_C = p.MARITAL_STATUS_C
LEFT JOIN ${s.clarity}.PATIENT_RACE r ON r.PAT_ID = p.PAT_ID AND r.LINE = 1
LEFT JOIN ${s.clarity}.ZC_PATIENT_RACE zr ON zr.PATIENT_RACE_C = r.PATIENT_RACE_C
LEFT JOIN ${s.clarity}.CLARITY_SER pcp ON pcp.PROV_ID = p.CUR_PCP_PROV_ID
WHERE p.PAT_ID = ${id}`,
    },
    { id: 'index', sources: ['p360'], tables: ['p360_patient'], sql: `SELECT * FROM ${s.p360}.p360_patient WHERE patient_id = ${id}` },
    {
      id: 'encounters',
      sources: ['clarity'],
      tables: ['PAT_ENC', 'PAT_ENC_HSP', 'PAT_ENC_DX', 'CLARITY_EDG', 'CLARITY_SER', 'CLARITY_DEP', 'ZC_DISP_ENC_TYPE', 'ZC_PAT_CLASS'],
      sql: `
SELECT CAST(e.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id,
       COALESCE(h.HOSP_ADMSN_TIME, e.APPT_TIME, CAST(e.CONTACT_DATE AS ${datetime(d)})) AS start,
       COALESCE(h.HOSP_DISCH_TIME, e.ENC_CLOSE_TIME) AS stop,
       t.NAME AS encounter_type, pc.NAME AS patient_class, ad.NAME AS admission_source, dd.NAME AS discharge_disposition,
       dx.DX_NAME AS reason, dx.CURRENT_ICD10_LIST AS reason_icd10,
       sv.PROV_NAME AS provider, sv.SPECIALTY AS provider_specialty, sv.CLINICIAN_TITLE AS provider_title,
       dp.DEPARTMENT_NAME AS department, dp.SPECIALTY AS department_specialty, dp.REV_LOC_NAME AS organization,
       dp.CITY AS city, e.APPT_STATUS_C AS appt_status
FROM ${timed(d, n, 'PAT_ENC')} e
LEFT JOIN ${s.clarity}.ZC_DISP_ENC_TYPE t ON t.DISP_ENC_TYPE_C = e.ENC_TYPE_C
LEFT JOIN ${timed(d, n, 'PAT_ENC_HSP')} h ON h.PAT_ENC_CSN_ID = e.PAT_ENC_CSN_ID
LEFT JOIN ${s.clarity}.ZC_PAT_CLASS pc ON pc.ADT_PAT_CLASS_C = h.ADT_PAT_CLASS_C
LEFT JOIN ${s.clarity}.ZC_ADM_SOURCE ad ON ad.ADMIT_SOURCE_C = h.ADMIT_SOURCE_C
LEFT JOIN ${s.clarity}.ZC_DISCH_DISP dd ON dd.DISCH_DISP_C = h.DISCH_DISP_C
LEFT JOIN ${s.clarity}.PAT_ENC_DX x ON x.PAT_ENC_CSN_ID = e.PAT_ENC_CSN_ID AND x.PRIMARY_DX_YN = 'Y'
LEFT JOIN ${s.clarity}.CLARITY_EDG dx ON dx.DX_ID = x.DX_ID
LEFT JOIN ${s.clarity}.CLARITY_SER sv ON sv.PROV_ID = e.VISIT_PROV_ID
LEFT JOIN ${s.clarity}.CLARITY_DEP dp ON dp.DEPARTMENT_ID = e.DEPARTMENT_ID
WHERE e.PAT_ID = ${id}
ORDER BY start`,
    },
    {
      id: 'labs',
      sources: ['clarity'],
      tables: ['ORDER_RESULTS', 'CLARITY_COMPONENT', 'ZC_RESULT_FLAG'],
      sql: `
SELECT r.RESULT_TIME AS date, CAST(r.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id, 'laboratory' AS category,
       c.NAME AS epic_name, c.LOINC_CODE AS code, r.ORD_NUM_VALUE AS value, r.ORD_VALUE AS value_text,
       COALESCE(r.REFERENCE_UNIT, c.DEFAULT_UNIT) AS units, r.REFERENCE_LOW AS ref_low, r.REFERENCE_HIGH AS ref_high,
       f.NAME AS result_flag, CAST(r.ORDER_PROC_ID AS VARCHAR(20)) AS order_id
FROM ${timed(d, n, 'ORDER_RESULTS')} r
JOIN ${s.clarity}.CLARITY_COMPONENT c ON c.COMPONENT_ID = r.COMPONENT_ID
LEFT JOIN ${s.clarity}.ZC_RESULT_FLAG f ON f.RESULT_FLAG_C = r.RESULT_FLAG_C
WHERE r.PAT_ID = ${id}
ORDER BY date`,
    },
    {
      id: 'vitals',
      sources: ['clarity'],
      tables: ['IP_FLWSHT_MEAS', 'IP_FLWSHT_REC', 'IP_FLO_GP_DATA', 'PAT_ENC'],
      sql: `
SELECT m.RECORDED_TIME AS date, CAST(e.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id, g.FLO_MEAS_NAME AS epic_name,
       g.DISP_NAME AS display_name, g.LOINC_CODE AS code, g.UNITS AS units, g.VAL_TYPE AS value_type,
       m.MEAS_VALUE AS value_text, TRY_CAST(m.MEAS_VALUE AS FLOAT) AS value
FROM ${s.clarity}.IP_FLWSHT_REC rc
JOIN ${timed(d, n, 'IP_FLWSHT_MEAS')} m ON m.FSD_ID = rc.FSD_ID
JOIN ${s.clarity}.IP_FLO_GP_DATA g ON g.FLO_MEAS_ID = m.FLO_MEAS_ID
LEFT JOIN ${s.clarity}.PAT_ENC e ON e.INPATIENT_DATA_ID = rc.INPATIENT_DATA_ID
WHERE rc.PAT_ID = ${id}
ORDER BY date`,
    },
    {
      id: 'conditions',
      sources: ['clarity'],
      tables: ['PROBLEM_LIST', 'CLARITY_EDG', 'ZC_PROBLEM_STATUS'],
      sql: `
SELECT CAST(pl.DIAG_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id, pl.NOTED_DATE AS onset, pl.RESOLVED_DATE AS resolved,
       e.DX_NAME AS description, e.CURRENT_ICD10_LIST AS icd10, e.SNOMED_CT_CODE AS snomed, z.NAME AS status,
       CAST(pl.PROBLEM_LIST_ID AS VARCHAR(20)) AS problem_id
FROM ${s.clarity}.PROBLEM_LIST pl
JOIN ${s.clarity}.CLARITY_EDG e ON e.DX_ID = pl.DX_ID
LEFT JOIN ${s.clarity}.ZC_PROBLEM_STATUS z ON z.PROBLEM_STATUS_C = pl.PROBLEM_STATUS_C
WHERE pl.PAT_ID = ${id}
ORDER BY onset`,
    },
    {
      id: 'visitDiagnoses',
      sources: ['clarity'],
      tables: ['PAT_ENC_DX', 'CLARITY_EDG'],
      sql: `
SELECT CAST(x.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id, x.CONTACT_DATE AS date, x.LINE AS line,
       x.PRIMARY_DX_YN AS is_primary, e.DX_NAME AS description, e.CURRENT_ICD10_LIST AS icd10
FROM ${s.clarity}.PAT_ENC_DX x
JOIN ${s.clarity}.CLARITY_EDG e ON e.DX_ID = x.DX_ID
WHERE x.PAT_ID = ${id}
ORDER BY date, line`,
    },
    {
      id: 'cohorts',
      sources: ['requests', 'omop'],
      tables: ['COHORT_REQUEST', 'QT_PATIENT_SET_COLLECTION', 'COHORT_QUERY_CONTEXT', 'i2b2_patient_mapping'],
      sql: `
SELECT r.QUERY_MASTER_ID AS query_master_id, r.TITLE AS title, r.STATUS AS status, r.REQUESTED_BY AS requested_by,
       r.REQUESTED_AT AS requested_at, r.DECIDED_BY AS decided_by, r.DECIDED_AT AS decided_at,
       r.DELIVERED_AT AS delivered_at, r.DELIVERY_LAKEHOUSE AS delivery_lakehouse, r.DELIVERED_PATIENTS AS delivered_patients,
       (SELECT COUNT(*) FROM ${s.crc}.QT_PATIENT_SET_COLLECTION p2 WHERE p2.RESULT_INSTANCE_ID = r.PATIENT_SET_RESULT_INSTANCE_ID) AS patients,
       c.NL_QUESTION AS question, c.QUERY_SUMMARY AS summary,
       (SELECT MAX(CAST(m2.patient_ide AS BIGINT)) FROM ${s.omop}.i2b2_patient_mapping m2
         WHERE m2.patient_num = ps.PATIENT_NUM AND m2.patient_ide_source = 'OMOP_PERSON_ID') AS person_id
FROM ${s.crc}.COHORT_REQUEST r                                         -- the cohort requests database
JOIN ${s.crc}.QT_PATIENT_SET_COLLECTION ps ON ps.RESULT_INSTANCE_ID = r.PATIENT_SET_RESULT_INSTANCE_ID
JOIN ${s.omop}.i2b2_patient_mapping m ON m.patient_num = ps.PATIENT_NUM AND m.patient_ide_source = 'EPIC_PAT_ID'
LEFT JOIN ${s.crc}.COHORT_QUERY_CONTEXT c ON c.QUERY_MASTER_ID = r.QUERY_MASTER_ID
WHERE m.patient_ide = ${id} AND r.STATUS IN ('APPROVED', 'DELIVERED')
ORDER BY r.QUERY_MASTER_ID DESC`,
    },
    {
      id: 'medications',
      sources: ['clarity'],
      tables: ['ORDER_MED', 'CLARITY_MEDICATION', 'ORDER_DX_MED', 'CLARITY_EDG', 'ZC_ORDER_STATUS', 'CLARITY_SER'],
      sql: `
SELECT CAST(o.ORDER_MED_ID AS VARCHAR(20)) AS order_id, CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id,
       COALESCE(o.START_DATE, o.ORDERING_DATE) AS start, o.END_DATE AS stop, m.NAME AS epic_name,
       m.GENERIC_NAME AS generic_name, m.STRENGTH AS strength, m.FORM AS form, m.THERA_CLASS AS therapeutic_class,
       m.PHARM_CLASS AS pharmaceutical_class, m.RXNORM_CODE AS rxnorm, dx.DX_NAME AS reason, st.NAME AS status,
       o.REFILLS AS refills, sv.PROV_NAME AS prescriber
FROM ${s.clarity}.ORDER_MED o
JOIN ${s.clarity}.CLARITY_MEDICATION m ON m.MEDICATION_ID = o.MEDICATION_ID
LEFT JOIN ${s.clarity}.ORDER_DX_MED om ON om.ORDER_MED_ID = o.ORDER_MED_ID AND om.LINE = 1
LEFT JOIN ${s.clarity}.CLARITY_EDG dx ON dx.DX_ID = om.DX_ID
LEFT JOIN ${s.clarity}.ZC_ORDER_STATUS st ON st.ORDER_STATUS_C = o.ORDER_STATUS_C
LEFT JOIN ${s.clarity}.CLARITY_SER sv ON sv.PROV_ID = o.AUTHRZING_PROV_ID
WHERE o.PAT_ID = ${id}
ORDER BY start`,
    },
    {
      id: 'procedures',
      sources: ['clarity'],
      tables: ['ORDER_PROC', 'CLARITY_EAP', 'ORDER_DX_PROC', 'CLARITY_EDG', 'ZC_ORDER_TYPE', 'ORDER_RAD_ACC_NUM'],
      sql: `
SELECT CAST(o.ORDER_PROC_ID AS VARCHAR(20)) AS order_id, CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id,
       COALESCE(o.PROC_START_TIME, o.ORDER_INST, CAST(o.ORDERING_DATE AS ${datetime(d)})) AS date,
       o.DESCRIPTION AS epic_name, ap.PROC_CODE AS code, ap.CODE_TYPE AS code_type, ap.PROC_CAT_NAME AS category,
       ot.NAME AS order_type, dx.DX_NAME AS reason, a.ACC_NUM AS accession
FROM ${timed(d, n, 'ORDER_PROC')} o
LEFT JOIN ${s.clarity}.CLARITY_EAP ap ON ap.PROC_ID = o.PROC_ID
LEFT JOIN ${s.clarity}.ZC_ORDER_TYPE ot ON ot.ORDER_TYPE_C = o.ORDER_TYPE_C
LEFT JOIN ${s.clarity}.ORDER_DX_PROC op ON op.ORDER_PROC_ID = o.ORDER_PROC_ID AND op.LINE = 1
LEFT JOIN ${s.clarity}.CLARITY_EDG dx ON dx.DX_ID = op.DX_ID
LEFT JOIN ${s.clarity}.ORDER_RAD_ACC_NUM a ON a.ORDER_PROC_ID = o.ORDER_PROC_ID AND a.LINE = 1
WHERE o.PAT_ID = ${id} AND (ot.NAME IS NULL OR ot.NAME <> 'Lab')
ORDER BY date`,
    },
    {
      id: 'studies',
      sources: ['pacs', 'clarity', 'documents'],
      tables: ['Study', 'Patient', 'ArchiveStore', 'ORDER_RAD_ACC_NUM', 'ORDER_PROC', 'document_index'],
      sql: `
SELECT st.StudyInstanceUID AS study_uid, st.AccessionNumber AS accession, st.StudyDateTime AS date,
       st.StudyDescription AS description, st.ModalitiesInStudy AS modalities, st.BodyPartExamined AS body_part,
       st.InstitutionName AS institution, st.ReferringPhysicianName AS referring, st.NumberOfStudyRelatedSeries AS series_count,
       st.NumberOfStudyRelatedInstances AS images, st.StudySizeMB AS size_mb, st.InstanceAvailability AS availability,
       st.SourceCollection AS source_collection, st.SourceLicense AS source_license, st.SourceDOI AS source_doi,
       ar.Name AS archive, CAST(o.ORDER_PROC_ID AS VARCHAR(20)) AS order_id, CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id,
       (SELECT MIN(di.DocumentId) FROM ${s.docs}.document_index di WHERE di.AccessionNumber = st.AccessionNumber) AS report_id
FROM ${s.pacs}.Study st                                           -- PACS database
JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey
JOIN ${s.pacs}.ArchiveStore ar ON ar.ArchiveStoreKey = st.ArchiveStoreKey
LEFT JOIN ${s.clarity}.ORDER_RAD_ACC_NUM a ON a.ACC_NUM = st.AccessionNumber  -- Epic order
LEFT JOIN ${s.clarity}.ORDER_PROC o ON o.ORDER_PROC_ID = a.ORDER_PROC_ID
WHERE pp.PatientID = ${mrn}
ORDER BY date`,
    },
    {
      id: 'series',
      sources: ['pacs'],
      tables: ['Series', 'Instance'],
      sql: `
SELECT se.SeriesInstanceUID AS series_uid, st.StudyInstanceUID AS study_uid, se.Modality AS modality,
       se.SeriesNumber AS series_number, se.SeriesDescription AS description, se.BodyPartExamined AS body_part,
       se.Manufacturer AS manufacturer, se.ManufacturerModelName AS model, se.SliceThicknessMM AS slice_mm,
       se.PixelSpacingMM AS pixel_mm, se.NumberOfSeriesRelatedInstances AS instances, se.SeriesSizeMB AS size_mb,
       se.InstanceAvailability AS availability,
       (SELECT MAX(i.TotalPixelMatrixColumns) FROM ${s.pacs}.Instance i WHERE i.SeriesKey = se.SeriesKey) AS width,
       (SELECT MAX(i.TotalPixelMatrixRows) FROM ${s.pacs}.Instance i WHERE i.SeriesKey = se.SeriesKey) AS height
FROM ${s.pacs}.Series se
JOIN ${s.pacs}.Study st ON st.StudyKey = se.StudyKey
WHERE se.StudyKey IN (${studiesOf})
ORDER BY st.StudyDateTime, se.SeriesNumber`,
    },
    {
      id: 'nodules',
      sources: ['pacs'],
      tables: ['NoduleFinding', 'Series'],
      sql: `
SELECT st.StudyInstanceUID AS study_uid, se.SeriesInstanceUID AS series_uid, n.NoduleLabel AS label,
       n.ReaderCount AS readers, n.DiameterMM AS diameter_mm, n.MaxDiameterMM AS max_diameter_mm, n.VolumeMM3 AS volume_mm3,
       n.Texture AS texture, n.Margin AS margin, n.Shape AS shape, n.Calcification AS calcification,
       n.MalignancyScore AS malignancy, n.SpiculationScore AS spiculation, n.Laterality AS laterality, n.Lobe AS lobe
FROM ${s.pacs}.NoduleFinding n
JOIN ${s.pacs}.Study st ON st.StudyKey = n.StudyKey
LEFT JOIN ${s.pacs}.Series se ON se.SeriesKey = n.SeriesKey
WHERE n.StudyKey IN (${studiesOf})
ORDER BY st.StudyDateTime, n.DiameterMM DESC`,
    },
    {
      id: 'showcase',
      sources: ['p360'],
      tables: ['p360_showcase'],
      sql: `
SELECT study_id, kind, section, date, atlas, title, subtitle, modality, description, note, subject, source, source_url,
       license, citation, folder, thumbnail, bytes, gigapixels
FROM ${s.p360}.p360_showcase WHERE patient_id = ${id} ORDER BY date`,
    },
    {
      id: 'showcaseParts',
      sources: ['p360'],
      tables: ['p360_showcase_part'],
      sql: `SELECT study_id, part, meta FROM ${s.p360}.p360_showcase_part WHERE patient_id = ${id} ORDER BY study_id, part`,
    },
    {
      id: 'viewer',
      sources: ['p360'],
      tables: ['p360_viewer_asset'],
      sql: `
SELECT series_uid, kind, folder, meta_json, bytes FROM ${s.p360}.p360_viewer_asset WHERE patient_id = ${id}`,
    },
    {
      id: 'documents',
      sources: ['documents'],
      tables: ['document_index', 'document_facts'],
      sql: `
SELECT di.DocumentId AS document_id, di.DocumentType AS type, di.Title AS title, di.Format AS format,
       di.IsScanned AS scanned, CAST(di.PAT_ENC_CSN_ID AS VARCHAR(20)) AS encounter_id, di.AccessionNumber AS accession,
       di.StudyInstanceUID AS study_uid, di.ServiceDateTime AS date, di.DocumentDateTime AS signed,
       di.AuthorName AS author, di.Department AS department, di.Campus AS campus, di.OneLakePath AS path,
       di.GroundTruthTextPath AS text_path, di.SizeBytes AS bytes, di.Words AS words,
       (SELECT COUNT(*) FROM ${s.docs}.document_facts f WHERE f.DocumentId = di.DocumentId) AS facts
FROM ${timed(d, n, 'document_index')} di
WHERE di.PAT_ID = ${id}
ORDER BY date`,
    },
    ...(coding ? codingQueries(d, n) : []),
  ];
}

/**
 * The coding story (Simulated): Epic's episodes, hospital accounts, codes, charges and claims (Clarity), the evidence
 * of the episodes' encounters (notes, ambient transcripts, results, flowsheets, administrations, orders), and the
 * coding command center's findings and actions on them (Patient360's p360_coding_* tables).
 * Run these queries only when the coding module is installed.
 */
export function codingQueries(d: Dialect, n: Names): QueryDef[] {
  const s = sqlNames(n);
  const id = param(d, 'id');
  // The patient's episodes: their own (the mother's pregnancy) and those their encounters are linked to (the newborn's
  // birth stay is linked to the mother's pregnancy episode).
  const episodes = `SELECT e0.EPISODE_ID FROM ${s.clarity}.EPISODE e0 WHERE e0.PAT_LINK_ID = ${id}
    UNION SELECT l0.EPISODE_ID FROM ${s.clarity}.EPISODE_LINK l0 JOIN ${s.clarity}.PAT_ENC c0 ON c0.PAT_ENC_CSN_ID = l0.PAT_ENC_CSN_ID
    WHERE c0.PAT_ID = ${id}`;
  // The encounters the evidence comes from: the episodes' and those of the notes the findings quote.
  const csns = `SELECT ce.pat_enc_csn_id FROM ${s.p360}.p360_coding_encounter ce WHERE ce.pat_id = ${id}
    UNION SELECT l.PAT_ENC_CSN_ID FROM ${s.clarity}.EPISODE_LINK l JOIN ${s.clarity}.PAT_ENC e ON e.PAT_ENC_CSN_ID = l.PAT_ENC_CSN_ID
    WHERE e.PAT_ID = ${id}
    UNION SELECT h.PAT_ENC_CSN_ID FROM ${s.clarity}.HNO_INFO h WHERE h.PAT_ID = ${id}`;
  const dx = (alias: string, column: string) =>
    `LEFT JOIN ${s.clarity}.CLARITY_EDG ${alias} ON ${alias}.DX_ID = t.${column}`;
  // Evidence a finding cites from elsewhere: an earlier result of the patient's, or the mother's for her newborn.
  const cited = (kind: string) => `SELECT c.result_id FROM ${s.p360}.p360_coding_citation c
    JOIN ${s.p360}.p360_coding_finding f ON f.finding_id = c.finding_id WHERE f.pat_id = ${id} AND c.kind = '${kind}'
    UNION SELECT cc.result_id FROM ${s.p360}.p360_coding_code_citation cc
    JOIN ${s.p360}.p360_coding_code k ON k.code_row_id = cc.code_row_id WHERE k.pat_id = ${id} AND cc.kind = '${kind}'`;
  const labId = `CONCAT(CAST(r.ORDER_PROC_ID AS VARCHAR(20)), '-', CAST(r.LINE AS VARCHAR(10)))`;
  const vitalId = `CONCAT(CAST(m.FSD_ID AS VARCHAR(20)), '-', CAST(m.LINE AS VARCHAR(10)))`;
  const medId = `CONCAT(CAST(a.ORDER_MED_ID AS VARCHAR(20)), '-', CAST(a.LINE AS VARCHAR(10)))`;
  return [
    {
      id: 'codingEpisodes',
      sources: ['clarity', 'p360'],
      tables: ['EPISODE', 'EPISODE_LINK', 'PAT_ENC', 'p360_coding_episode'],
      sql: `
SELECT CAST(ep.EPISODE_ID AS VARCHAR(20)) AS episode_id, ep.PAT_LINK_ID AS owner_id, ep.NAME AS epic_name,
       ep.STATUS_C AS status_c, ep.START_DATE AS start_date, ep.END_DATE AS end_date,
       ce.name AS title, ce.kind, ce.status, ce.summary, ce.as_of, CAST(ce.parent_episode_id AS VARCHAR(20)) AS parent_episode_id,
       ce.next_visit, ce.next_visit_date, CAST(ce.next_visit_csn AS VARCHAR(20)) AS next_visit_csn
FROM ${s.clarity}.EPISODE ep                                           -- Epic episodes
LEFT JOIN ${s.p360}.p360_coding_episode ce                          -- the coding command center's view
  ON ce.episode_id = ep.EPISODE_ID AND ce.pat_id = ep.PAT_LINK_ID
WHERE ep.EPISODE_ID IN (${episodes})
ORDER BY ep.START_DATE`,
    },
    {
      id: 'codingLinks',
      sources: ['clarity'],
      tables: ['EPISODE_LINK', 'PAT_ENC', 'PATIENT'],
      sql: `
SELECT CAST(l.EPISODE_ID AS VARCHAR(20)) AS episode_id, l.LINE AS line, CAST(l.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn,
       e.PAT_ID AS pat_id, CONCAT(p.PAT_FIRST_NAME, ' ', p.PAT_LAST_NAME) AS name, e.CONTACT_DATE AS date
FROM ${s.clarity}.EPISODE_LINK l
JOIN ${s.clarity}.PAT_ENC e ON e.PAT_ENC_CSN_ID = l.PAT_ENC_CSN_ID
JOIN ${s.clarity}.PATIENT p ON p.PAT_ID = e.PAT_ID
WHERE l.EPISODE_ID IN (${episodes})
ORDER BY l.EPISODE_ID, e.CONTACT_DATE, l.LINE`,
    },
    {
      // The other patient's episode of a pair (a newborn's stay under the mother's pregnancy): the parent of one of the
      // patient's episodes, or a child of one.
      id: 'codingRelated',
      sources: ['p360', 'clarity'],
      tables: ['p360_coding_episode', 'PATIENT'],
      sql: `
SELECT CAST(r.episode_id AS VARCHAR(20)) AS episode_id, CAST(r.parent_episode_id AS VARCHAR(20)) AS parent_episode_id,
       r.pat_id, CONCAT(p.PAT_FIRST_NAME, ' ', p.PAT_LAST_NAME) AS name, r.name AS title, r.kind, r.csns
FROM ${s.p360}.p360_coding_episode r
JOIN ${s.clarity}.PATIENT p ON p.PAT_ID = r.pat_id
WHERE r.pat_id <> ${id}
  AND (r.parent_episode_id IN (${episodes})
       OR r.episode_id IN (SELECT m.parent_episode_id FROM ${s.p360}.p360_coding_episode m WHERE m.episode_id IN (${episodes})))`,
    },
    {
      id: 'codingEncounters',
      sources: ['p360'],
      tables: ['p360_coding_encounter'],
      sql: `
SELECT CAST(ce.pat_enc_csn_id AS VARCHAR(20)) AS csn, CAST(ce.episode_id AS VARCHAR(20)) AS episode_id,
       CAST(ce.hsp_account_id AS VARCHAR(20)) AS har, ce.kind, ce.label, ce.seq, ce.account_label, ce.setting, ce.status
FROM ${s.p360}.p360_coding_encounter ce
WHERE ce.pat_id = ${id}
ORDER BY ce.seq`,
    },
    {
      id: 'codingHars',
      sources: ['clarity'],
      tables: ['HSP_ACCOUNT', 'ZC_ACCT_BASECLS_HA', 'ZC_ACCT_BILLSTS_HA', 'CLARITY_EPM', 'CLARITY_DRG'],
      sql: `
SELECT CAST(a.HSP_ACCOUNT_ID AS VARCHAR(20)) AS har, CAST(a.PRIM_ENC_CSN_ID AS VARCHAR(20)) AS csn,
       bc.NAME AS account_class, a.ADM_DATE_TIME AS admitted, a.DISCH_DATE_TIME AS discharged, a.TOT_CHGS AS total_charges,
       py.PAYOR_NAME AS payer, py.FINANCIAL_CLASS_NAME AS payer_kind, dg.DRG_NUMBER AS drg, dg.DRG_NAME AS drg_name,
       a.BILL_DRG_WEIGHT AS drg_weight, a.BILL_DRG_MDC_VAL AS drg_mdc, bs.NAME AS billing_status
FROM ${timed(d, n, 'HSP_ACCOUNT')} a                                   -- hospital accounts (HARs)
LEFT JOIN ${s.clarity}.ZC_ACCT_BASECLS_HA bc ON bc.ACCT_BASECLS_HA_C = a.ACCT_BASECLS_HA_C
LEFT JOIN ${s.clarity}.ZC_ACCT_BILLSTS_HA bs ON bs.ACCT_BILLSTS_HA_C = a.ACCT_BILLSTS_HA_C
LEFT JOIN ${s.clarity}.CLARITY_EPM py ON py.PAYOR_ID = a.PRIMARY_PAYOR_ID
LEFT JOIN ${s.clarity}.CLARITY_DRG dg ON dg.DRG_ID = a.FINAL_DRG_ID
WHERE a.PAT_ID = ${id}
ORDER BY a.ADM_DATE_TIME`,
    },
    {
      id: 'codingAccounts',
      sources: ['p360'],
      tables: ['p360_coding_account'],
      sql: `
SELECT CAST(a.hsp_account_id AS VARCHAR(20)) AS har, a.claim_id, CAST(a.episode_id AS VARCHAR(20)) AS episode_id,
       a.account_kind, a.label, a.payer_name, a.payer_kind, a.drg_billed, a.drg_billed_title, a.drg_billed_weight,
       a.drg_billed_severity, a.drg_supported, a.drg_supported_title, a.drg_supported_weight, a.drg_supported_severity,
       a.price_billed, a.price_supported, a.payment_effect, a.payment_note, a.drg_provisional, a.drg_note, a.what_if,
       a.recovery, a.recovery_note, a.scope, a.scope_note, a.scope_rule_id, a.scope_rule_title
FROM ${s.p360}.p360_coding_account a
WHERE a.pat_id = ${id}`,
    },
    {
      id: 'codingClaims',
      sources: ['clarity'],
      tables: ['HSP_CLAIM_PRINT', 'CLARITY_EPM', 'CLARITY_SER'],
      sql: `
SELECT c.CLAIM_PRINT_ID AS claim_id, c.CLAIM_FORM AS form, c.CLAIM_STATUS AS status, c.SUBMIT_DATE AS billed_on,
       c.TOT_CHGS AS total, c.CLM_FREQ_CODE AS frequency, c.ORIGINAL_CLAIM_PRINT_ID AS original_claim_id,
       py.PAYOR_NAME AS payer, CAST(c.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, CAST(c.HSP_ACCOUNT_ID AS VARCHAR(20)) AS har,
       c.FROM_DATE AS from_date, c.TO_DATE AS to_date, c.TYPE_OF_BILL AS type_of_bill, c.NOTE AS note,
       sv.PROV_NAME AS billing_provider, c.PAYER_CLAIM_NUMBER AS payer_claim_number, c.ACCEPTED_DATE AS accepted_on,
       c.PAID_DATE AS paid_on, c.PAID_AMT AS paid_amount, c.EXPECTED_PAYMENT AS expected_payment,
       c.DENIAL_REASON AS denial_reason, c.SCOPE AS scope, c.SCOPE_NOTE AS scope_note, c.SCOPE_RULE_ID AS scope_rule_id,
       c.SCOPE_RULE_TITLE AS scope_rule_title
FROM ${s.clarity}.HSP_CLAIM_PRINT c                                     -- claims, institutional and professional
LEFT JOIN ${s.clarity}.CLARITY_EPM py ON py.PAYOR_ID = c.PAYOR_ID
LEFT JOIN ${s.clarity}.CLARITY_SER sv ON sv.PROV_ID = c.BILLING_PROV_ID
WHERE c.PAT_ID = ${id}
ORDER BY c.FROM_DATE, c.CLAIM_PRINT_ID`,
    },
    {
      id: 'codingRemits',
      sources: ['clarity'],
      tables: ['CL_RMT_CLM_INFO', 'HSP_CLAIM_PRINT'],
      sql: `
SELECT r.IMAGE_ID AS remit_id, r.CLAIM_PRINT_ID AS claim_id, r.ICN AS payer_claim_number, r.PAYMENT_DATE AS paid_on,
       r.CLAIM_CHRG_AMT AS charged, r.ALLOWED_AMT AS allowed, r.CLAIM_PAID_AMT AS paid, r.PAT_RESP_AMT AS patient_responsibility,
       r.CARC_TEXT AS adjustments, r.RARC_TEXT AS remarks, r.DENIAL_CATEGORY AS denial_category, r.NOTE AS note
FROM ${s.clarity}.CL_RMT_CLM_INFO r                                     -- 835 remittances
WHERE r.CLAIM_PRINT_ID IN (SELECT c.CLAIM_PRINT_ID FROM ${s.clarity}.HSP_CLAIM_PRINT c WHERE c.PAT_ID = ${id})
ORDER BY r.PAYMENT_DATE, r.IMAGE_ID`,
    },
    {
      id: 'codingClaimEvents',
      sources: ['p360', 'clarity'],
      tables: ['p360_coding_claim_event', 'HSP_CLAIM_PRINT'],
      sql: `
SELECT e.claim_id, e.seq, e.ts, e.source, e.status, e.code, e.message
FROM ${s.p360}.p360_coding_claim_event e                                -- submission, 999, 277CA and 835 history
WHERE e.claim_id IN (SELECT c.CLAIM_PRINT_ID FROM ${s.clarity}.HSP_CLAIM_PRINT c WHERE c.PAT_ID = ${id})
ORDER BY e.claim_id, e.seq`,
    },
    {
      id: 'codingAccountDx',
      sources: ['clarity'],
      tables: ['HSP_ACCT_DX_LIST', 'HSP_ACCOUNT', 'CLARITY_EDG', 'ZC_DX_POA'],
      sql: `
SELECT CAST(x.HSP_ACCOUNT_ID AS VARCHAR(20)) AS har, CAST(a.PRIM_ENC_CSN_ID AS VARCHAR(20)) AS csn, x.LINE AS line,
       e.CURRENT_ICD10_LIST AS code, e.DX_NAME AS label, COALESCE(z.ABBR, CAST(x.FINAL_DX_POA_C AS VARCHAR(10))) AS poa,
       z.NAME AS poa_name
FROM ${s.clarity}.HSP_ACCT_DX_LIST x                                    -- the account's final diagnoses, with POA
JOIN ${s.clarity}.HSP_ACCOUNT a ON a.HSP_ACCOUNT_ID = x.HSP_ACCOUNT_ID
JOIN ${s.clarity}.CLARITY_EDG e ON e.DX_ID = x.DX_ID
LEFT JOIN ${s.clarity}.ZC_DX_POA z ON z.DX_POA_C = x.FINAL_DX_POA_C
WHERE a.PAT_ID = ${id}
ORDER BY x.HSP_ACCOUNT_ID, x.LINE`,
    },
    {
      id: 'codingAccountPx',
      sources: ['clarity'],
      tables: ['HSP_ACCT_PX_LIST', 'HSP_ACCOUNT', 'CL_ICD_PX'],
      sql: `
SELECT CAST(x.HSP_ACCOUNT_ID AS VARCHAR(20)) AS har, CAST(a.PRIM_ENC_CSN_ID AS VARCHAR(20)) AS csn, x.LINE AS line,
       p.REF_BILL_CODE AS code, p.ICD_PX_NAME AS label, x.PROC_DATE AS date
FROM ${s.clarity}.HSP_ACCT_PX_LIST x                                    -- ICD-10-PCS procedures
JOIN ${s.clarity}.HSP_ACCOUNT a ON a.HSP_ACCOUNT_ID = x.HSP_ACCOUNT_ID
JOIN ${s.clarity}.CL_ICD_PX p ON p.ICD_PX_ID = x.FINAL_ICD_PX_ID
WHERE a.PAT_ID = ${id}
ORDER BY x.HSP_ACCOUNT_ID, x.LINE`,
    },
    {
      id: 'codingAccountCpt',
      sources: ['clarity'],
      tables: ['HSP_ACCT_CPT_CODES', 'HSP_ACCOUNT'],
      sql: `
SELECT CAST(x.HSP_ACCOUNT_ID AS VARCHAR(20)) AS har, CAST(a.PRIM_ENC_CSN_ID AS VARCHAR(20)) AS csn, x.LINE AS line,
       x.CPT_CODE AS code, x.CPT_CODE_DATE AS date, x.CPT_MODIFIERS AS modifiers, x.CPT_QUANTITY AS units
FROM ${s.clarity}.HSP_ACCT_CPT_CODES x                                  -- the account's CPT and HCPCS codes
JOIN ${s.clarity}.HSP_ACCOUNT a ON a.HSP_ACCOUNT_ID = x.HSP_ACCOUNT_ID
WHERE a.PAT_ID = ${id}
ORDER BY x.HSP_ACCOUNT_ID, x.LINE`,
    },
    {
      id: 'codingProCharges',
      sources: ['clarity'],
      tables: ['ARPB_TRANSACTIONS', 'CLARITY_EDG', 'CLARITY_SER'],
      sql: `
SELECT CAST(t.TX_ID AS VARCHAR(30)) AS tx_id, CAST(t.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, t.CLAIM_PRINT_ID AS claim_id,
       t.CHARGE_STATUS AS charge_status, t.SERVICE_DATE AS date, t.CPT_CODE AS code,
       CONCAT_WS(',', t.MODIFIER_ONE, t.MODIFIER_TWO, t.MODIFIER_THREE, t.MODIFIER_FOUR) AS modifiers,
       t.PROCEDURE_QUANTITY AS units, t.AMOUNT AS amount, sv.PROV_NAME AS provider,
       d1.CURRENT_ICD10_LIST AS dx1, d1.DX_NAME AS dx1_name, d2.CURRENT_ICD10_LIST AS dx2, d2.DX_NAME AS dx2_name,
       d3.CURRENT_ICD10_LIST AS dx3, d3.DX_NAME AS dx3_name, d4.CURRENT_ICD10_LIST AS dx4, d4.DX_NAME AS dx4_name,
       d5.CURRENT_ICD10_LIST AS dx5, d5.DX_NAME AS dx5_name, d6.CURRENT_ICD10_LIST AS dx6, d6.DX_NAME AS dx6_name
FROM ${s.clarity}.ARPB_TRANSACTIONS t                                   -- professional charges
${dx('d1', 'PRIMARY_DX_ID')}
${dx('d2', 'DX_TWO_ID')}
${dx('d3', 'DX_THREE_ID')}
${dx('d4', 'DX_FOUR_ID')}
${dx('d5', 'DX_FIVE_ID')}
${dx('d6', 'DX_SIX_ID')}
LEFT JOIN ${s.clarity}.CLARITY_SER sv ON sv.PROV_ID = t.SERV_PROVIDER_ID
WHERE t.PATIENT_ID = ${id} AND t.TX_TYPE_C = 1
ORDER BY t.SERVICE_DATE, t.TX_ID`,
    },
    {
      id: 'codingCodes',
      sources: ['p360'],
      tables: ['p360_coding_code'],
      sql: `
SELECT CAST(c.pat_enc_csn_id AS VARCHAR(20)) AS csn, CAST(c.hsp_account_id AS VARCHAR(20)) AS har, c.claim_id, c.record,
       c.family, c.code, c.label, c.role, c.line, c.poa, c.poa_supported, c.cc_mcc, c.hcc, c.assigned, c.supported,
       c.finding_id, c.drg_role, c.drg_role_note, c.service_date, c.modifiers, c.units, c.tx_id, c.dx_pointers,
       c.line_status, c.line_note, c.code_row_id, c.on_claim, c.claim_ref, c.support_summary, c.support_found_by,
       c.can_add, c.can_add_reason, c.change_kind, c.kind, c.source_ref, c.finding_ids, c.blocked_by, c.claim_ids,
       c.seq_supported, c.anesthesia_minutes, c.place_of_service, c.revenue_code, c.dx_row_ids, c.service_row_ids
FROM ${s.p360}.p360_coding_code c                                       -- as billed against what the record supports
WHERE c.pat_id = ${id}
ORDER BY c.record, CASE WHEN c.hsp_account_id IS NULL THEN 1 ELSE 0 END, c.hsp_account_id,
         CASE WHEN c.claim_id IS NULL THEN 1 ELSE 0 END, c.claim_id, CASE WHEN c.line IS NULL THEN 1 ELSE 0 END, c.line,
         c.family, c.code_row_id                                        -- one order in DuckDB and T-SQL (nulls last)`,
    },
    {
      id: 'codingFindings',
      sources: ['p360'],
      tables: ['p360_coding_finding'],
      sql: `
SELECT f.finding_id, f.pat_id, CAST(f.episode_id AS VARCHAR(20)) AS episode_id, CAST(f.pat_enc_csn_id AS VARCHAR(20)) AS csn,
       CAST(f.hsp_account_id AS VARCHAR(20)) AS har, f.claim_id, f.record, f.kind, f.kind_label, f.code_coded,
       f.code_coded_name, f.code_supported, f.code_supported_name, f.poa_coded, f.poa_supported, f.critical,
       f.critical_reasons, f.critical_reasons_text, f.payment_effect, f.at_risk, f.payment_note, f.from_drg, f.to_drg,
       f.quality_effect, f.deadline, f.summary, f.why, f.status, f.status_label, f.is_open, f.confidence, f.epic_action,
       f.action_ids, f.found_by, f.account_label, f.p360_url, f.ccc_url, f.urgency, f.value_coded, f.value_supported,
       f.review_json, f.urgency_label, f.is_inpatient, f.recovery, f.recovery_note, f.topic, f.change_kind
FROM ${s.p360}.p360_coding_finding f                                    -- the coding command center's findings
WHERE f.pat_id = ${id}
ORDER BY f.finding_id`,
    },
    {
      // Its own query, so a copy of the table without these columns (Fabric before 33 --fabric) still shows the rest.
      id: 'codingFindingNotes',
      sources: ['p360'],
      tables: ['p360_coding_finding'],
      sql: `
SELECT f.finding_id, f.note_says, f.notes_searched
FROM ${s.p360}.p360_coding_finding f                                    -- what the signed notes say about a question
WHERE f.pat_id = ${id}
ORDER BY f.finding_id`,
    },
    {
      id: 'codingCitations',
      sources: ['p360'],
      tables: ['p360_coding_citation', 'p360_coding_finding'],
      sql: `
SELECT c.finding_id, c.seq, c.kind, c.label, c.quote, c.value, c.detail, c.note_id, c.span_start, c.span_end,
       c.transcript_id, c.turn, c.result_id, c.result_time, c.rule_id, c.rule_version, c.rule_title, c.url, c.library_url
FROM ${s.p360}.p360_coding_citation c
JOIN ${s.p360}.p360_coding_finding f ON f.finding_id = c.finding_id
WHERE f.pat_id = ${id}
ORDER BY c.finding_id, c.seq`,
    },
    {
      id: 'codingCodeCitations',
      sources: ['p360'],
      tables: ['p360_coding_code_citation', 'p360_coding_code'],
      sql: `
SELECT c.code_row_id, c.seq, c.kind, c.label, c.quote, c.value, c.detail, c.note_id, c.span_start, c.span_end,
       c.transcript_id, c.turn, c.result_id, c.result_time, c.rule_id, c.rule_version, c.rule_title, c.url, c.library_url
FROM ${s.p360}.p360_coding_code_citation c                              -- what each code line rests on
WHERE c.code_row_id IN (SELECT k.code_row_id FROM ${s.p360}.p360_coding_code k WHERE k.pat_id = ${id})
ORDER BY c.code_row_id, c.seq`,
    },
    {
      id: 'codingActions',
      sources: ['p360'],
      tables: ['p360_coding_action'],
      sql: `
SELECT a.action_id, a.finding_id, a.finding_ids, a.pat_id, CAST(a.episode_id AS VARCHAR(20)) AS episode_id,
       CAST(a.pat_enc_csn_id AS VARCHAR(20)) AS csn, CAST(a.hsp_account_id AS VARCHAR(20)) AS har, a.claim_id, a.kind,
       a.epic_action, a.epic_target, a.title, a.summary, a.status, a.status_label, a.who_acts, a.approver_role, a.tier,
       a.dollars, a.due_date, a.drafted_ts, a.submitted_ts, a.updated_ts, a.ccc_url, a.query_json, a.simulated,
       a.due_label, a.due_days_left, a.epic_step, a.next_step, a.depends_on, a.second_review
FROM ${s.p360}.p360_coding_action a                                     -- simulated Epic actions
WHERE a.pat_id = ${id}
ORDER BY a.action_id`,
    },
    {
      id: 'codingNotes',
      sources: ['clarity'],
      tables: ['HNO_INFO', 'HNO_NOTE_TEXT', 'CLARITY_SER'],
      sql: `
SELECT CAST(h.NOTE_ID AS VARCHAR(30)) AS note_id, CAST(h.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, h.NOTE_TYPE AS kind,
       h.NOTE_TITLE AS title, h.DATE_OF_SERVIC_DTTM AS service_from, h.SIGNED_DTTM AS signed, h.NOTE_STATUS AS status,
       sv.PROV_NAME AS author,
       sv.CLINICIAN_TITLE AS author_title, sv.SPECIALTY AS author_specialty, t.LINE AS line, t.NOTE_TEXT AS text
FROM ${timed(d, n, 'HNO_INFO')} h                                      -- notes, their text in lines
JOIN ${s.clarity}.HNO_NOTE_TEXT t ON t.NOTE_ID = h.NOTE_ID
LEFT JOIN ${s.clarity}.CLARITY_SER sv ON sv.PROV_ID = h.CURRENT_AUTHOR_ID
WHERE h.PAT_ID = ${id}
ORDER BY h.DATE_OF_SERVIC_DTTM, h.NOTE_ID, t.LINE`,
    },
    {
      id: 'codingTranscripts',
      sources: ['documents'],
      tables: ['ambient_transcript', 'document_index'],
      sql: `
SELECT a.TranscriptId AS transcript_id, a.DocumentId AS document_id, CAST(a.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn,
       di.Title AS title, a.Turn AS turn, a.TurnTime AS ts, a.Speaker AS speaker, a.Role AS role, a.Text AS text
FROM ${s.docs}.ambient_transcript a                                     -- ambient recordings, one row per turn
LEFT JOIN ${s.docs}.document_index di ON di.DocumentId = a.DocumentId
WHERE a.PAT_ID = ${id}
ORDER BY a.DocumentId, a.Turn`,
    },
    {
      id: 'codingLabs',
      sources: ['clarity'],
      tables: ['ORDER_RESULTS', 'CLARITY_COMPONENT', 'ZC_RESULT_FLAG'],
      sql: `
SELECT ${labId} AS result_id, r.PAT_ID AS pat_id,
       CAST(r.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, COALESCE(c.NAME, op.DESCRIPTION) AS epic_name, c.LOINC_CODE AS code,
       r.RESULT_TIME AS ts, r.ORD_NUM_VALUE AS value, r.ORD_VALUE AS value_text,
       COALESCE(r.REFERENCE_UNIT, c.DEFAULT_UNIT) AS unit, r.REFERENCE_LOW AS ref_low, r.REFERENCE_HIGH AS ref_high, f.NAME AS flag
FROM ${timed(d, n, 'ORDER_RESULTS')} r
LEFT JOIN ${s.clarity}.CLARITY_COMPONENT c ON c.COMPONENT_ID = r.COMPONENT_ID
LEFT JOIN ${s.clarity}.ORDER_PROC op ON op.ORDER_PROC_ID = r.ORDER_PROC_ID
LEFT JOIN ${s.clarity}.ZC_RESULT_FLAG f ON f.RESULT_FLAG_C = r.RESULT_FLAG_C
WHERE (r.PAT_ID = ${id} AND r.PAT_ENC_CSN_ID IN (${csns})) OR ${labId} IN (${cited('lab')})
ORDER BY ts, result_id`,
    },
    {
      id: 'codingVitals',
      sources: ['clarity'],
      tables: ['IP_FLWSHT_REC', 'IP_FLWSHT_MEAS', 'IP_FLO_GP_DATA', 'PAT_ENC'],
      sql: `
SELECT ${vitalId} AS result_id, rc.PAT_ID AS pat_id,
       CAST(e.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, COALESCE(g.FLO_MEAS_NAME, m.FLO_MEAS_ID) AS epic_name,
       g.DISP_NAME AS display_name, g.LOINC_CODE AS code, g.UNITS AS unit, m.RECORDED_TIME AS ts, m.MEAS_VALUE AS value_text
FROM ${s.clarity}.IP_FLWSHT_REC rc
JOIN ${timed(d, n, 'IP_FLWSHT_MEAS')} m ON m.FSD_ID = rc.FSD_ID
LEFT JOIN ${s.clarity}.IP_FLO_GP_DATA g ON g.FLO_MEAS_ID = m.FLO_MEAS_ID
JOIN ${s.clarity}.PAT_ENC e ON e.INPATIENT_DATA_ID = rc.INPATIENT_DATA_ID
WHERE (rc.PAT_ID = ${id} AND e.PAT_ENC_CSN_ID IN (${csns})) OR ${vitalId} IN (${cited('vital')})
ORDER BY ts, result_id`,
    },
    {
      id: 'codingMeds',
      sources: ['clarity'],
      tables: ['MAR_ADMIN_INFO', 'ORDER_MED', 'CLARITY_MEDICATION', 'ZC_MAR_RSLT', 'ORDER_DX_MED', 'CLARITY_EDG'],
      sql: `
SELECT ${medId} AS result_id, o.PAT_ID AS pat_id,
       CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn, a.TAKEN_TIME AS ts, COALESCE(m.NAME, o.DESCRIPTION) AS epic_name,
       m.GENERIC_NAME AS generic_name, a.SIG AS dose, a.DOSE_UNIT AS dose_unit, a.ROUTE AS route, z.NAME AS action,
       dx.DX_NAME AS reason
FROM ${timed(d, n, 'MAR_ADMIN_INFO')} a                                -- administrations
JOIN ${s.clarity}.ORDER_MED o ON o.ORDER_MED_ID = a.ORDER_MED_ID
LEFT JOIN ${s.clarity}.CLARITY_MEDICATION m ON m.MEDICATION_ID = o.MEDICATION_ID
LEFT JOIN ${s.clarity}.ZC_MAR_RSLT z ON z.RESULT_C = a.MAR_ACTION_C
LEFT JOIN ${s.clarity}.ORDER_DX_MED om ON om.ORDER_MED_ID = o.ORDER_MED_ID AND om.LINE = 1
LEFT JOIN ${s.clarity}.CLARITY_EDG dx ON dx.DX_ID = om.DX_ID
WHERE o.PAT_ID = ${id} OR ${medId} IN (${cited('med')})
UNION ALL
SELECT CAST(o.ORDER_MED_ID AS VARCHAR(20)), o.PAT_ID, CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)), CAST(o.ORDERING_DATE AS ${datetime(d)}),
       COALESCE(m.NAME, o.DESCRIPTION), m.GENERIC_NAME, NULL, NULL, NULL, 'Ordered', dx.DX_NAME
FROM ${s.clarity}.ORDER_MED o                                           -- orders never given in hospital (prescriptions)
LEFT JOIN ${s.clarity}.CLARITY_MEDICATION m ON m.MEDICATION_ID = o.MEDICATION_ID
LEFT JOIN ${s.clarity}.ORDER_DX_MED om ON om.ORDER_MED_ID = o.ORDER_MED_ID AND om.LINE = 1
LEFT JOIN ${s.clarity}.CLARITY_EDG dx ON dx.DX_ID = om.DX_ID
WHERE ((o.PAT_ID = ${id} AND o.PAT_ENC_CSN_ID IN (${csns})) OR CAST(o.ORDER_MED_ID AS VARCHAR(20)) IN (${cited('med')}))
  AND NOT EXISTS (SELECT 1 FROM ${s.clarity}.MAR_ADMIN_INFO a2 WHERE a2.ORDER_MED_ID = o.ORDER_MED_ID)
ORDER BY ts, result_id`,
    },
    {
      id: 'codingOrders',
      sources: ['clarity'],
      tables: ['ORDER_PROC', 'CLARITY_EAP', 'ZC_ORDER_TYPE'],
      sql: `
SELECT CAST(o.ORDER_PROC_ID AS VARCHAR(20)) AS result_id, o.PAT_ID AS pat_id, CAST(o.PAT_ENC_CSN_ID AS VARCHAR(20)) AS csn,
       COALESCE(o.PROC_START_TIME, o.ORDER_INST, CAST(o.ORDERING_DATE AS ${datetime(d)})) AS ts, ot.NAME AS kind,
       o.DESCRIPTION AS name, ap.PROC_CODE AS code
FROM ${timed(d, n, 'ORDER_PROC')} o
LEFT JOIN ${s.clarity}.CLARITY_EAP ap ON ap.PROC_ID = o.PROC_ID
LEFT JOIN ${s.clarity}.ZC_ORDER_TYPE ot ON ot.ORDER_TYPE_C = o.ORDER_TYPE_C
WHERE (o.PAT_ID = ${id} AND o.PAT_ENC_CSN_ID IN (${csns})) OR CAST(o.ORDER_PROC_ID AS VARCHAR(20)) IN (${cited('order')})
ORDER BY ts, result_id`,
    },
  ];
}

/** The statement shown in Read in place: one patient's imaging, joining Epic, the PACS database and the documents. */
export function showcaseSql(n: Names): string {
  return epicQueries('tsql', n).find((q) => q.id === 'studies')!.sql.trim();
}

/**
 * An Epic patient's tumour genomes: the TCGA cases behind their biopsy slides (Patient360's p360_genome, from the
 * pathology crosswalk), in the genomics silo. Run only for patients the index flags with a genome.
 */
export function epicGenomeQueries(d: Dialect, n: Names): QueryDef[] {
  const s = sqlNames(n);
  const id = param(d, 'id');
  const cases = `SELECT g.tcga_barcode FROM ${s.p360}.p360_genome g WHERE g.patient_id = ${id}`;
  const q = (qid: string, table: string, sql: string): QueryDef => ({ id: qid, sources: ['p360', 'genomics'], tables: ['p360_genome', table], sql });
  return [
    {
      id: 'genomes',
      sources: ['p360', 'genomics'],
      tables: ['p360_genome', 'molecular_profile'],
      sql: `
SELECT g.tcga_barcode AS barcode, g.cohort, g.specimen, g.slide_series_uid, m.*
FROM ${s.p360}.p360_genome g                                         -- the biopsy slide's TCGA case
JOIN ${s.gen}.molecular_profile m ON m.patient_id = g.tcga_barcode    -- tumour genomics
WHERE g.patient_id = ${id}
ORDER BY g.ordinal`,
    },
    q('genomeMutations', 'somatic_mutation',
      `SELECT m.patient_id AS barcode, m.gene, m.protein_change, m.mutation_type, m.variant_type, m.chromosome, m.start_pos, m.vaf, m.is_driver_gene
       FROM ${s.gen}.somatic_mutation m WHERE m.patient_id IN (${cases})`),
    q('genomeSegments', 'copy_number_segment',
      `SELECT patient_id AS barcode, chromosome, start_pos, end_pos, segment_mean FROM ${s.gen}.copy_number_segment WHERE patient_id IN (${cases})`),
    q('genomeCopyNumber', 'gene_copy_number',
      `SELECT patient_id AS barcode, gene, alteration, "call", is_driver_gene FROM ${s.gen}.gene_copy_number WHERE patient_id IN (${cases})`),
    q('genomeExpression', 'gene_expression',
      `SELECT patient_id AS barcode, gene, z_score FROM ${s.gen}.gene_expression WHERE patient_id IN (${cases})`),
    q('genomeImmune', 'immune_cell_fraction',
      `SELECT patient_id AS barcode, cell_type, fraction FROM ${s.gen}.immune_cell_fraction WHERE patient_id IN (${cases})`),
    {
      id: 'genomeReference',
      sources: ['p360', 'genomics'],
      tables: ['p360_genome', 'cohort_reference', 'molecular_profile'],
      sql: `SELECT m.patient_id AS barcode, r.metric, r.n, r.quantiles_json FROM ${s.gen}.cohort_reference r
            JOIN ${s.gen}.molecular_profile m ON m.cohort_study = r.cohort_study WHERE m.patient_id IN (${cases})`,
    },
  ];
}

/** Queries a record can do without: the data requests (cohort apps) and the genomes (genomics silo). */
export const optional = (queryId: string) =>
  queryId === 'cohorts' || queryId.startsWith('genome') || queryId.startsWith('showcase');

/** The genomes from epicGenomeQueries' rows, in the crosswalk's order. */
function epicGenomes(rows: Record<string, Row[]>): Genome[] {
  const of = (key: string, barcode: string) => (rows[key] ?? []).filter((r) => r.barcode === barcode);
  return (rows.genomes ?? []).map((p): Genome => {
    const barcode = String(p.barcode);
    const muts = of('genomeMutations', barcode);
    const counts = new Map<string, number>();
    for (const m of muts) counts.set(String(m.mutation_type), (counts.get(String(m.mutation_type)) ?? 0) + 1);
    const study = String(p.cohort_study ?? '').replace(/_tcga_pan_can_atlas_2018$/, '');
    return {
      barcode,
      cancer: STUDY_CANCER[study] ?? String(p.cohort ?? 'same-type'),
      slideSeriesUid: str(p.slide_series_uid),
      profile: { ...p, patient_id: barcode },
      drivers: muts.filter((m) => Number(m.is_driver_gene) === 1).sort((a, b) => (num(b.vaf) ?? -1) - (num(a.vaf) ?? -1)),
      mutationMap: mutationMap(muts),
      mutationCounts: [...counts].map(([mutation_type, n]) => ({ mutation_type, n })).sort((a, b) => b.n - a.n),
      segments: of('genomeSegments', barcode),
      copyNumber: of('genomeCopyNumber', barcode),
      expression: of('genomeExpression', barcode),
      immuneCells: of('genomeImmune', barcode),
      reference: of('genomeReference', barcode),
    };
  });
}

/* ================================================================== assembling an Epic patient */

const str = (v: Cell | undefined) => (v === null || v === undefined || v === '' ? null : String(v));
const num = (v: Cell | undefined) => {
  if (v === null || v === undefined || v === '') return null;
  const x = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(x) ? x : null;
};

const ACRONYMS = new Set([
  'CT', 'MRI', 'MR', 'XR', 'US', 'ECG', 'EKG', 'HIV', 'COPD', 'BMI', 'LDL', 'HDL', 'BUN', 'AST', 'ALT', 'MCV', 'MCH',
  'MCHC', 'RDW', 'MPV', 'PDW', 'WBC', 'RBC', 'TNM', 'PSA', 'DNA', 'RNA', 'ICU', 'ED', 'II', 'III', 'IV', 'COVID-19',
  'SARS-COV-2', 'HPV', 'MMR', 'DTAP', 'TDAP', 'IPV', 'HIB', 'PPD', 'INR', 'TSH', 'A1C', 'EGFR', 'CO2', 'PH',
]);

/** "COMBINED CHEMOTHERAPY AND RADIATION THERAPY" -> "Combined chemotherapy and radiation therapy". */
export function sentence(text: string | null | undefined): string {
  if (!text) return '';
  if (/[a-z]/.test(text)) return text;
  const words = text.toLowerCase().split(/(\s+|\/|-(?=[A-Za-z]))/);
  const out = words.map((w) => (ACRONYMS.has(w.toUpperCase().replace(/[,;:.()]/g, '')) ? w.toUpperCase() : w)).join('');
  // Brand names, as in "[Epogen]"
  const branded = out.replace(/\[([^\]]+)\]/g, (_, b: string) => `[${b.replace(/\b\w/g, (c) => c.toUpperCase())}]`);
  return branded.charAt(0).toUpperCase() + branded.slice(1);
}


/** Campus codes in department names (CMC PRIMARY CARE). */
const CAMPUS = /^(CMC|CBH|CWH|CSC|CCH|CCI|CNS)\b/;

/** "BOTSFORD, SONDRA" -> "Sondra Botsford"; "CONTOSO MEDICAL CENTER" -> "Contoso Medical Center"; departments keep the campus code. */
export function properName(text: string | null | undefined, kind: 'person' | 'place' = 'place'): string | null {
  if (!text) return null;
  if (/[a-z]/.test(text)) return text;
  const title = (s: string) => s.toLowerCase().replace(/\b([a-z])/g, (c) => c.toUpperCase()).replace(/\b(And|Of|The|For)\b/g, (w) => w.toLowerCase());
  if (kind === 'person') {
    const [last, first] = text.split(/,\s*/);
    const name = first ? `${first} ${last}` : last;
    return title(name).replace(/\b(Md|Do|Np|Pa|Rn)\b/g, (w) => w.toUpperCase());
  }
  const campus = CAMPUS.exec(text)?.[0];
  return campus ? `${campus} ${title(text.slice(campus.length).trim())}` : title(text);
}

/** Epic visit types and patient classes, as the visit classes the timeline draws (lib/clinical.ts VISIT_CLASS). */
export function visitClass(encounterType: string | null, patientClass: string | null): string {
  if (encounterType === 'Hospital Encounter') {
    if (patientClass === 'Emergency') return 'emergency';
    if (patientClass === 'Inpatient' || patientClass === 'Observation') return 'inpatient';
    return 'outpatient';
  }
  switch (encounterType) {
    case 'Preventive Care Visit':
      return 'wellness';
    case 'Office Visit':
      return 'ambulatory';
    case 'Hospital Outpatient Visit':
      return 'outpatient';
    case 'Urgent Care':
      return 'urgentcare';
    case 'Telemedicine':
      return 'virtual';
    case 'Documentation':
      return 'documentation';
    default:
      return 'ambulatory';
  }
}

/**
 * LOINC display names for the results and flowsheet rows in Clarity. The record's vocabulary (src/lib/clinical.ts)
 * names, groups and gives reference ranges by these; the Epic name travels with each row as epic_name.
 */
export const LOINC_NAMES: Record<string, string> = {
  '8302-2': 'Body Height', '29463-7': 'Body Weight', '39156-5': 'Body mass index (BMI) [Ratio]',
  '8480-6': 'Systolic Blood Pressure', '8462-4': 'Diastolic Blood Pressure', '8867-4': 'Heart rate',
  '9279-1': 'Respiratory rate', '8310-5': 'Body temperature', '2708-6': 'Oxygen saturation in Arterial blood',
  '72514-3': 'Pain severity - 0-10 verbal numeric rating [Score] - Reported',
  '9843-4': 'Head Occipital-frontal circumference', '77606-2': 'Weight-for-length Per age and sex',
  '59576-9': 'Body mass index (BMI) [Percentile] Per age and sex', '72166-2': 'Tobacco smoking status',
  '71802-3': 'Housing status', '4548-4': 'Hemoglobin A1c/Hemoglobin.total in Blood',
  '2339-0': 'Glucose [Mass/volume] in Blood', '6299-2': 'Urea nitrogen [Mass/volume] in Blood',
  '38483-4': 'Creatinine [Mass/volume] in Blood',
  '33914-3': 'Glomerular filtration rate/1.73 sq M.predicted [Volume Rate/Area] in Serum, Plasma or Blood by Creatinine-based formula (MDRD)',
  '2947-0': 'Sodium [Moles/volume] in Blood', '6298-4': 'Potassium [Moles/volume] in Blood',
  '2069-3': 'Chloride [Moles/volume] in Blood', '20565-8': 'Carbon dioxide  total [Moles/volume] in Blood',
  '49765-1': 'Calcium [Mass/volume] in Blood', '2885-2': 'Protein [Mass/volume] in Serum or Plasma',
  '1751-7': 'Albumin [Mass/volume] in Serum or Plasma', '10834-0': 'Globulin [Mass/volume] in Serum by calculation',
  '1975-2': 'Bilirubin.total [Mass/volume] in Serum or Plasma',
  '6768-6': 'Alkaline phosphatase [Enzymatic activity/volume] in Serum or Plasma',
  '1742-6': 'Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma',
  '1920-8': 'Aspartate aminotransferase [Enzymatic activity/volume] in Serum or Plasma',
  '2093-3': 'Cholesterol [Mass/volume] in Serum or Plasma',
  '18262-6': 'Cholesterol in LDL [Mass/volume] in Serum or Plasma by Direct assay',
  '2085-9': 'Cholesterol in HDL [Mass/volume] in Serum or Plasma', '2571-8': 'Triglycerides',
  '718-7': 'Hemoglobin [Mass/volume] in Blood', '4544-3': 'Hematocrit [Volume Fraction] of Blood by Automated count',
  '6690-2': 'Leukocytes [#/volume] in Blood by Automated count', '789-8': 'Erythrocytes [#/volume] in Blood by Automated count',
  '787-2': 'MCV [Entitic volume] by Automated count', '785-6': 'MCH [Entitic mass] by Automated count',
  '786-4': 'MCHC [Mass/volume] by Automated count', '21000-5': 'Erythrocyte [DistWidth] in Blood by Automated count',
  '777-3': 'Platelets [#/volume] in Blood by Automated count',
  '32207-3': 'Platelet distribution width [Entitic volume] in Blood by Automated count',
  '32623-1': 'Platelet [Entitic mean volume] in Blood by Automated count',
  '14959-1': 'Microalbumin/Creatinine [Mass Ratio] in Urine', '5767-9': 'Appearance of Urine',
  '5803-2': 'pH of Urine by Test strip', '5792-7': 'Glucose [Presence] in Urine by Test strip',
  '5794-3': 'Hemoglobin [Presence] in Urine by Test strip', '5799-2': 'Leukocyte esterase [Presence] in Urine by Test strip',
  '2514-8': 'Ketones [Presence] in Urine by Test strip', '32167-9': 'Clarity of Urine',
};

/** LOINC codes of the flowsheet rows that carry the cancer course. */
export const CANCER_LOINC: Record<string, string> = {
  '21908-9': 'stage',
  '21905-5': 'T',
  '21906-3': 'N',
  '21907-1': 'M',
  '88040-1': 'response',
  '59557-9': 'treatment_status',
  '44667-4': 'metastasis_site',
};

/** A cancer on the problem list: ICD-10 C (malignant) or D0 (in situ), or named as one; never a suspicion. */
const isCancer = (name: string | null, icd10: string | null) =>
  !/suspected/i.test(name ?? '') &&
  (!!(icd10 && /^(C|D0)/.test(icd10)) || /malignant|carcinoma|lymphoma|leukemia|leukaemia|melanoma/i.test(name ?? ''));
const CANCER_PROCEDURE = /chemotherapy|radiation|radiotherapy|brachytherapy|excision|resection|mastectomy|lumpectomy|lobectomy|colectomy|prostatectomy|biopsy|teleradiotherapy|ablation/i;
const CANCER_DRUG_CLASS = /antineoplastic/i;

function iso(v: Cell | undefined): string | null {
  const s = str(v);
  return s ? s.slice(0, 10) : null;
}

const daysBetween = (a: string, b: string) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86_400_000);

/**
 * Builds the record bundle the UI reads from the rows of epicQueries(). The shape follows the reference app's
 * (encounters, observations, conditions, medications, diagnoses, treatments, ...), so its timeline and tabs work;
 * Epic's own names and codes travel with each row.
 */
export function assembleEpic(
  rows: Record<string, Row[]>,
  access: PatientBundle['access'],
  provenance: Provenance,
  links: CodingLinks = CODING_LINKS
): PatientBundle {
  const patient: Row = { ...(rows.patient[0] ?? {}) };
  const index = rows.index[0] ?? null;

  // A scheduled appointment (APPT_STATUS_C 1) or one dated after today hasn't taken place: it reads as planned, and
  // the patient's last contact leaves it out.
  const today = new Date().toISOString().slice(0, 10);
  const encounters = rows.encounters.map((e): Row => ({
    ...e,
    planned: Number(e.appt_status) === 1 || (iso(e.start) ?? '') > today,
    encounter_class: visitClass(str(e.encounter_type), str(e.patient_class)),
    description: str(e.encounter_type) === 'Hospital Encounter' && e.patient_class ? `${str(e.patient_class)} stay` : str(e.encounter_type),
    duration_minutes:
      e.start && e.stop ? Math.max(0, Math.round((Date.parse(String(e.stop)) - Date.parse(String(e.start))) / 60_000)) : null,
    reason: sentence(str(e.reason)) || null,
    provider: properName(str(e.provider), 'person'),
    department: properName(str(e.department)),
    organization: properName(str(e.organization)),
    synthetic: true,
  }));

  // Results and flowsheet values as one list of observations; blood pressure is stored as "120/80" in one row.
  const observations: Row[] = [];
  for (const r of rows.labs) {
    observations.push({ ...r, name: LOINC_NAMES[str(r.code) ?? ''] ?? sentence(str(r.epic_name)), source: 'Clarity ORDER_RESULTS', synthetic: true });
  }
  const cancerFacts: Row[] = [];
  for (const r of rows.vitals) {
    const code = str(r.code) ?? '';
    if (CANCER_LOINC[code]) {
      cancerFacts.push({ ...r, fact: CANCER_LOINC[code] });
      continue;
    }
    const text = str(r.value_text);
    if (code.includes('/') && text && /^\d+(\.\d+)?\/\d+(\.\d+)?$/.test(text)) {
      const [sys, dia] = text.split('/').map(Number);
      const [c1, c2] = code.split('/');
      observations.push({ ...r, category: 'vital-signs', name: LOINC_NAMES[c1] ?? 'Systolic Blood Pressure', code: c1, value: sys, value_text: null, units: 'mm[Hg]', source: 'Clarity flowsheets', synthetic: true });
      observations.push({ ...r, category: 'vital-signs', name: LOINC_NAMES[c2] ?? 'Diastolic Blood Pressure', code: c2, value: dia, value_text: null, units: 'mm[Hg]', source: 'Clarity flowsheets', synthetic: true });
      continue;
    }
    const category = /SMOKING|ORIENTATION|HOUSING|ABUSE|HIV|INSURANCE|VISIT HISTORY/i.test(str(r.epic_name) ?? '') ? 'survey' : 'vital-signs';
    observations.push({ ...r, category, name: LOINC_NAMES[code] ?? sentence(str(r.display_name) ?? str(r.epic_name)), source: 'Clarity flowsheets', synthetic: true });
  }
  observations.sort((a, z) => String(a.date ?? '').localeCompare(String(z.date ?? '')));

  const conditions = rows.conditions.map((c): Row => ({
    ...c,
    description: sentence(str(c.description)),
    source: 'Clarity PROBLEM_LIST',
    synthetic: true,
  }));
  const medications = rows.medications.map((m): Row => ({
    ...m,
    description: sentence(str(m.epic_name)),
    reason: sentence(str(m.reason)) || null,
    prescriber: properName(str(m.prescriber), 'person'),
    synthetic: true,
  }));
  const procedures = rows.procedures
    .filter((p) => !p.accession)
    .map((p): Row => ({ ...p, description: sentence(str(p.epic_name)), reason: sentence(str(p.reason)) || null, synthetic: true }));

  // ---- Cancer course, when the problem list has a cancer: the first one anchors the course.
  const cancers = conditions.filter((c) => isCancer(str(c.description), str(c.icd10)));
  cancers.sort((a, z) => String(a.onset ?? '').localeCompare(String(z.onset ?? '')));
  const dxDate = iso(cancers[0]?.onset);
  const lastContact =
    [...encounters.filter((e) => !e.planned).map((e) => iso(e.start)), ...rows.studies.map((s) => iso(s.date)), ...rows.documents.map((d) => iso(d.date))]
      .filter((x): x is string => !!x)
      .sort()
      .pop() ?? null;
  const death = iso(patient.death_date);
  const stageRows = cancerFacts.filter((f) => f.fact === 'stage' && str(f.value_text));
  const tnm = ['T', 'N', 'M']
    .map((k) => cancerFacts.find((f) => f.fact === k && str(f.value_text)))
    .filter(Boolean)
    .map((f) => str(f!.value_text))
    .join(' ');

  const diagnoses: Row[] = [];
  const followUps: Row[] = [];
  const treatments: Row[] = [];
  if (dxDate) {
    cancers.forEach((c, i) =>
      diagnoses.push({
        day: daysBetween(dxDate, iso(c.onset)!),
        classification: i === 0 ? 'Primary' : 'Subsequent primary',
        primary_diagnosis: str(c.description),
        icd10: str(c.icd10),
        site: null,
        date: iso(c.onset),
        resolved: iso(c.resolved),
      })
    );
    for (const f of cancerFacts.filter((x) => x.fact === 'metastasis_site' && str(x.value_text))) {
      diagnoses.push({ day: daysBetween(dxDate, iso(f.date)!), classification: 'Metastasis', site: str(f.value_text), primary_diagnosis: null, date: iso(f.date) });
    }
    for (const f of cancerFacts.filter((x) => x.fact === 'response' && str(x.value_text))) {
      followUps.push({ day: daysBetween(dxDate, iso(f.date)!), disease_response: str(f.value_text), timepoint: 'Treatment response', evidence: 'Clarity flowsheet', date: iso(f.date) });
    }
    // Orders for the same drug, or sessions of the same procedure, less than 45 days apart are one course.
    const courses = new Map<string, { type: string; agent: string | null; site: string | null; source: string; spans: { start: string; end: string; orders: string[] }[] }>();
    const addCourse = (key: string, base: { type: string; agent: string | null; site: string | null; source: string }, start: string, end: string, order: string) => {
      const c = courses.get(key) ?? { ...base, spans: [] };
      courses.set(key, c);
      const last = c.spans[c.spans.length - 1];
      if (last && daysBetween(last.end, start) <= 45) {
        if (end > last.end) last.end = end;
        last.orders.push(order);
      } else c.spans.push({ start, end, orders: [order] });
    };
    const byStart = (a: Row, z: Row) => String(a.start ?? a.date ?? '').localeCompare(String(z.start ?? z.date ?? ''));
    for (const m of medications.filter((x) => CANCER_DRUG_CLASS.test(str(x.therapeutic_class) ?? '')).sort(byStart)) {
      const start = iso(m.start);
      if (!start) continue;
      const agent = sentence(str(m.generic_name));
      const hormone = /leuprolide|exemestane|anastrozole|letrozole|tamoxifen|bicalutamide|goserelin|degarelix|enzalutamide|abiraterone/i.test(agent);
      addCourse(`d:${agent}`, { type: hormone ? 'Hormone Therapy' : 'Chemotherapy', agent, site: null, source: 'Clarity ORDER_MED' }, start, iso(m.stop) ?? start, str(m.order_id) ?? '');
    }
    for (const p of [...procedures].sort(byStart)) {
      const name = str(p.epic_name) ?? '';
      if (!CANCER_PROCEDURE.test(name) || /biopsy/i.test(name)) continue;
      const start = iso(p.date);
      if (!start) continue;
      const radiation = /radiation|radiotherapy|brachy/i.test(name);
      addCourse(`p:${name}`, { type: radiation ? 'Radiation Therapy' : 'Surgery', agent: null, site: sentence(name), source: 'Clarity ORDER_PROC' }, start, start, str(p.order_id) ?? '');
    }
    for (const c of courses.values()) {
      for (const s of c.spans) {
        treatments.push({
          given: true,
          treatment_type: c.type,
          agent: c.agent,
          anatomic_site: c.site,
          start_date: s.start,
          end_date: s.end > s.start ? s.end : null,
          outcome: null,
          orders: s.orders.length,
          order_ids: s.orders.join(','),
          source: c.source,
        });
      }
    }
    treatments.sort((a, z) => String(a.start_date).localeCompare(String(z.start_date)));
  }
  Object.assign(patient, {
    pcp: properName(str(patient.pcp), 'person'),
    vital_status: death ? 'Dead' : 'Alive',
    diagnosis_date: dxDate,
    cancer_type: cancers[0] ? str(cancers[0].description) : null,
    cancers: cancers.map((c) => str(c.description)).join('; ') || null,
    stage: stageRows.length ? str(stageRows[stageRows.length - 1].value_text) : null,
    tnm: tnm || null,
    last_contact_date: death ?? lastContact,
    age: num(index?.age),
    age_at_diagnosis: dxDate && patient.birth_date ? Math.floor(daysBetween(iso(patient.birth_date)!, dxDate) / 365.25) : null,
    days_to_last_contact: dxDate && lastContact ? daysBetween(dxDate, lastContact) : null,
    tcga_barcode: str(index?.tcga_barcode),
    lidc_subject: str(index?.lidc_subject),
  });

  // ---- Imaging: studies from the PACS index; slides are the SM series, everything else radiology. Series with
  // viewer files (scripts/25_patient360_viewers.py) carry where they are and what they hold.
  const viewer = new Map((rows.viewer ?? []).map((v) => [str(v.series_uid), v]));
  const metaOf = (uid: Cell | undefined): Record<string, unknown> | null => {
    const v = viewer.get(str(uid ?? null));
    try {
      return v ? (JSON.parse(String(v.meta_json)) as Record<string, unknown>) : null;
    } catch {
      return null;
    }
  };
  const folderOf = (uid: Cell | undefined) => str(viewer.get(str(uid ?? null))?.folder);
  const series = rows.series;
  const studies = rows.studies.map((st): Row => ({ ...st, description: str(st.description), date: str(st.date) }));
  const isSlide = (s: Row) => /SM/.test(str(s.modalities) ?? '') || str(s.modality) === 'SM';
  const slideSeries = series.filter((s) => str(s.modality) === 'SM');
  const genomes = epicGenomes(rows);
  const slides = slideSeries.map((s, i) => {
    const st = studies.find((x) => x.study_uid === s.study_uid);
    const meta = metaOf(s.series_uid);
    const folder = folderOf(s.series_uid);
    return {
      ...s,
      ...(meta && folder
        ? {
            tile_root: folder,
            thumbnail_path: `${folder}/${String(meta.thumbnail)}`,
            levels: meta.levels as number,
            tile_count: meta.tileCount as number,
            mpp: (meta.mpp as number) ?? null,
            objective_power: (meta.objectivePower as number) ?? null,
            raw_bytes: meta.rawBytes as number,
            width: (meta.width as number) ?? s.width,
            height: (meta.height as number) ?? s.height,
          }
        : {}),
      slide_id: str(s.series_uid),
      role: 'diagnostic',
      sort_order: i,
      date: iso(st?.date),
      specimen: sentence(str(st?.description)),
      accession: str(st?.accession),
      barcode: str(st?.source_collection),
      report_id: str(st?.report_id),
      // The TCGA case whose tumour this slide is, when the genomics silo has its genome.
      genome: genomes.find((g) => g.slideSeriesUid === s.series_uid)?.barcode ?? null,
    } as Row;
  });
  const radiologyStudies = studies
    .filter((s) => !isSlide(s))
    .map((s): Row => ({
      ...s,
      date: iso(s.date),
      nodules: rows.nodules.filter((n) => n.study_uid === s.study_uid).length,
    }));
  const radiologySeries = series
    .filter((s) => !['SM', 'SEG', 'SR'].includes(str(s.modality) ?? ''))
    .map((s): Row => {
      const date = iso(studies.find((x) => x.study_uid === s.study_uid)?.date);
      const meta = metaOf(s.series_uid);
      const folder = folderOf(s.series_uid);
      const known = (v: Cell | undefined) => (str(v) && str(v)!.toUpperCase() !== 'UNKNOWN' ? str(v) : null);
      const base: Row = {
        ...s,
        description: known(s.description),
        manufacturer: known(s.manufacturer),
        model: known(s.model),
        date,
        day: dxDate && date ? daysBetween(dxDate, date) : null,
        epic: true,
        raw_bytes: (num(s.size_mb) ?? 0) * 1e6,
        raw_files: num(s.instances),
      };
      if (!meta || !folder) return base;
      if (meta.volume) {
        const nodules = (meta.nodules ?? {}) as Record<string, unknown>;
        return {
          ...base,
          series_key: folder.split('/').pop() ?? null,
          volume_path: `${folder}/${String(meta.volume)}`,
          labels_path: meta.labels ? `${folder}/${String(meta.labels)}` : null,
          labels_lut_path: meta.labelsLut ? `${folder}/${String(meta.labelsLut)}` : null,
          labels_kind: 'radiologists',
          ai_measures: Object.keys(nodules).length ? JSON.stringify(nodules) : null,
          ai_algorithm: Object.keys(nodules).length ? 'A voxel is included when at least half of the LIDC radiologists who outlined the nodule drew it.' : null,
          volume_bytes: num(viewer.get(str(s.series_uid))?.bytes),
          dims: meta.dims ? JSON.stringify(meta.dims) : null,
          spacing_mm: meta.spacingMm ? JSON.stringify(meta.spacingMm) : null,
          images: (meta.images as number) ?? num(s.instances),
          slice_thickness_mm: (meta.sliceThicknessMm as number) ?? num(s.slice_mm),
          thumbnail_path: `${folder}/${String(meta.thumbnail)}`,
          geometry_assumed: !!meta.geometryAssumed,
        };
      }
      if (Array.isArray(meta.images)) {
        return { ...base, xray_folder: folder, xray_images: JSON.stringify(meta.images) };
      }
      return base;
    });

  const pathologyReport = rows.documents.find((d) => d.type === 'Pathology Report');

  return {
    source: 'epic',
    patient,
    index,
    header: {
      patient_id: patient.patient_id,
      display_name: patient.display_name,
      observations: observations.length,
      slide_count: slides.length,
      radiology_studies: radiologyStudies.length,
    },
    diagnoses,
    treatments,
    followUps,
    biomarkers: [],
    observations,
    encounters,
    conditions,
    medications,
    immunizations: [],
    allergies: [],
    procedures,
    careplans: [],
    report: {
      text: '',
      pdfPath: pathologyReport && pathologyReport.scanned ? str(pathologyReport.path) : null,
      pdfBytes: pathologyReport ? num(pathologyReport.bytes) : null,
      gdcFileId: null,
      source: pathologyReport ? str(pathologyReport.document_id) : null,
    },
    summary: null,
    ...genomeFields(genomes[0]),
    genomes,
    slide: slides[0] ?? null,
    slides,
    radiologyStudies,
    radiologySeries,
    studies,
    nodules: rows.nodules,
    documents: rows.documents,
    visitDiagnoses: rows.visitDiagnoses.map((v): Row => ({ ...v, description: sentence(str(v.description)) })),
    cohorts: rows.cohorts ?? [],
    showcase: (rows.showcase ?? []).map((r) => ({
      ...r,
      date: iso(r.date),
      meta_json: (rows.showcaseParts ?? [])
        .filter((p) => p.study_id === r.study_id)
        .sort((a, z) => Number(a.part) - Number(z.part))
        .map((p) => String(p.meta ?? ''))
        .join(''),
    })),
    coding: assembleCoding(rows, String(patient.patient_id ?? ''), encounters, links),
    access,
    provenance,
  };
}

/* ================================================================== assembling the coding story */

/** Where the coding command center answers: its worklist (`?f=<finding_id>`) and its rules and sources (`?rule=`). */
export type CodingLinks = { worklist: string; library: string };
export const CODING_LINKS: CodingLinks = { worklist: 'http://127.0.0.1:8774/#/worklist', library: 'http://127.0.0.1:8774/#/library' };

/** The demo's words for the export's critical-reason tokens, when it carries no text of its own. */
const CRITICAL_REASON: Record<string, string> = {
  payment: 'Changes payment',
  unsupported: "A billed code the record doesn't support",
  quality: 'Moves a quality measure or public report',
  deadline: 'Filing deadline within 7 days',
  missed_hcc: 'A missed risk-adjusting (HCC) diagnosis',
};
const FINDING_STATUS: Record<string, string> = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved', dismissed: 'Dismissed' };

const truthy = (v: Cell | undefined) => v === true || v === 1 || v === '1' || v === 'true' || v === 'True';
const CHANGE_KINDS: CodingChangeKind[] = ['add', 'remove', 'replace', 'poa', 'resequence', 'modifier', 'none'];
/** The claim changes in a comma list ("resequence,poa"), in order; a kind the contract doesn't name is left out. */
const changeKinds = (v: Cell | undefined) =>
  items(v).map((k) => CHANGE_KINDS.find((x) => x === k.toLowerCase())).filter((k): k is CodingChangeKind => !!k);
/** dx, px or service, from the code set, for a line the export doesn't label. */
const lineKind = (family: string) => (family === 'icd10cm' ? 'dx' : family === 'icd10pcs' ? 'px' : 'service');

/** A list kept in one text column: comma-separated, or a JSON array. */
function items(v: Cell | undefined, sep: string | RegExp = ','): string[] {
  const s = str(v);
  if (!s) return [];
  if (s.startsWith('[')) {
    try {
      const a: unknown = JSON.parse(s);
      if (Array.isArray(a)) return a.map((x) => String(x).trim()).filter(Boolean);
    } catch {
      // plain text after all
    }
  }
  return s.split(sep).map((x) => x.trim()).filter(Boolean);
}
const when = (v: Cell | undefined) => {
  const s = str(v);
  return s ? s.replace(' ', 'T') : null;
};
const codeKey = (v: Cell | undefined) => String(v ?? '').replace(/\./g, '').toUpperCase();
const uniq = <T,>(xs: (T | null | undefined)[]) => [...new Set(xs.filter((x): x is T => x !== null && x !== undefined))];

function parseJson<T>(v: Cell | undefined, fallback: T): T {
  const s = str(v);
  if (!s) return fallback;
  try {
    return JSON.parse(s) as T;
  } catch {
    return fallback;
  }
}

/** "A41.9,R65.20" with names "Sepsis | Severe sepsis" as code references. */
function codeRefs(codes: Cell | undefined, names: Cell | undefined, poa: Cell | undefined): CodingCodeRef[] {
  const labels = items(names, ' | ');
  return items(codes).map((code, i) => ({ code, label: labels[i] ?? labels[0] ?? code, poa: str(poa) }));
}

function foundBy(v: Cell | undefined): CodingFoundBy | null {
  const o = parseJson<Record<string, unknown> | null>(v, null);
  if (!o || typeof o !== 'object') return null;
  const text = (x: unknown) => (x === null || x === undefined || x === '' ? null : String(x));
  const model = o.model && typeof o.model === 'object' ? (o.model as Record<string, unknown>) : null;
  return {
    path: text(o.path) ?? 'rules',
    model: model ? text(model.name ?? model.model) : text(o.model),
    prompt_version: text(o.prompt_version ?? model?.prompt_version),
    rules: (Array.isArray(o.rules) ? (o.rules as Record<string, unknown>[]) : []).map((r) => ({
      rule_id: String(r.rule_id ?? r.id ?? ''),
      version: text(r.version),
      title: text(r.title),
      url: text(r.url),
      library_url: text(r.library_url),
    })),
    checks: (Array.isArray(o.checks) ? o.checks : []).map((c) => (typeof c === 'string' ? c : String((c as Record<string, unknown>)?.label ?? c))),
    matched: (Array.isArray(o.matched) ? o.matched : []).map((m) => (typeof m === 'string' ? m : JSON.stringify(m))),
    text: text(o.text),
  };
}

/** Plain names of flowsheet rows by LOINC code, for the coding evidence (Epic's own display names are terse). */
const VITAL_NAMES: Record<string, string> = {
  '8310-5': 'Temperature', '8867-4': 'Heart rate', '9279-1': 'Respiratory rate', '2708-6': 'Oxygen saturation',
  '59408-5': 'Oxygen saturation', '8480-6/8462-4': 'Blood pressure', '8480-6': 'Systolic blood pressure',
  '8462-4': 'Diastolic blood pressure', '8478-0': 'Mean arterial pressure', '72514-3': 'Pain score',
  '9269-2': 'Glasgow Coma Scale', '3151-8': 'Oxygen flow', '9187-6': 'Urine output', '29463-7': 'Weight',
  '8302-2': 'Height', '39156-5': 'Body mass index', '55284-4': 'Blood pressure', '11367-0': 'Fetal heart rate',
  '55283-6': 'Fetal heart rate', '8339-4': 'Birth weight', '9843-4': 'Head circumference',
};
/** UCUM units as people write them; scores and categories have none. */
const plainUnit = (u: string | null) =>
  !u || /^\{.*\}$/.test(u) ? null : ({ Cel: '°C', 'mm[Hg]': 'mmHg', 'kg/m2': 'kg/m²', '[degF]': '°F', 'L/min': 'L/min' } as Record<string, string>)[u] ?? u;

const isEm = (code: string) => /^99[2-4]\d\d$/.test(code);

/** The DRGs an account would group to if the record said more (a JSON array in the export). */
function whatIf(v: Cell | undefined): CodingWhatIf[] {
  const list = parseJson<unknown>(v, []);
  if (!Array.isArray(list)) return [];
  const n = (x: unknown) => (typeof x === 'number' ? x : x === null || x === undefined || x === '' ? null : Number.isFinite(Number(x)) ? Number(x) : null);
  return list
    .filter((x): x is Record<string, unknown> => !!x && typeof x === 'object')
    .map((x) => ({ label: String(x.label ?? ''), drg: String(x.drg ?? ''), title: x.title ? String(x.title) : null, weight: n(x.weight), price: n(x.price) }));
}

/** "837 submitted", "999 accepted", "277CA rejected", "835 paid": a claim's event from its source and status. */
function claimEvent(source: string | null, status: string | null): string {
  const kind = /835/.test(source ?? '') ? '835' : /277/.test(source ?? '') ? '277CA' : /999/.test(source ?? '') ? '999' : '837';
  return `${kind} ${status ?? ''}`.trim();
}

/** The two readings of a level the coder decides (a JSON object in the export). */
function reviewOf(v: Cell | undefined): CodingFinding['review'] {
  const o = parseJson<Record<string, unknown> | null>(v, null);
  if (!o || typeof o !== 'object') return null;
  const t = (x: unknown) => (x === null || x === undefined || x === '' ? null : String(x));
  return { if_high: t(o.if_high), if_moderate: t(o.if_moderate) };
}

/** A physician query as the command center drafted it (a JSON object in the export). */
function secondReviewOf(v: Cell | undefined): CodingSecondReview | null {
  const o = parseJson<Record<string, unknown> | null>(v, null);
  if (!o || typeof o !== 'object') return null;
  const text = (x: unknown) => (x === null || x === undefined || x === '' ? null : String(x));
  const first = o.first_approval && typeof o.first_approval === 'object' ? (o.first_approval as Record<string, unknown>) : null;
  return {
    required: o.required === true,
    reason: text(o.reason),
    role: text(o.role),
    first_approval: first ? { by: text(first.by), ts: text(first.ts), via: text(first.via), claim_id: text(first.claim_id) } : null,
    done: o.done === true,
    label: text(o.label),
  };
}

function queryOf(v: Cell | undefined): CodingAction['query'] {
  const q = parseJson<Record<string, unknown> | null>(v, null);
  if (!q || typeof q !== 'object') return null;
  const list = (x: unknown) => (Array.isArray(x) ? x : []);
  const text = (x: unknown) => (typeof x === 'string' ? x : String((x as Record<string, unknown>)?.text ?? (x as Record<string, unknown>)?.label ?? JSON.stringify(x)));
  const to = q.to && typeof q.to === 'object' ? (q.to as Record<string, unknown>).name : q.to;
  return {
    title: q.title ? String(q.title) : null,
    question: q.question ? String(q.question) : null,
    options: list(q.options).map(text),
    indicators: list(q.indicators).map((i) => ({
      text: text(i),
      source: i && typeof i === 'object' && (i as Record<string, unknown>).source ? String((i as Record<string, unknown>).source) : null,
    })),
    to: to ? String(to) : null,
    text: q.text ? String(q.text) : null,
  };
}
const procFamily = (code: string) => (/^[A-Z]/i.test(code) ? 'hcpcs' : 'cpt');

/** Professional claims chain from an original to its replacements; the chain is named by its original. */
function claimRoot(claims: CodingClaim[], id: string): string {
  const seen = new Set<string>();
  let cur = id;
  for (;;) {
    const c = claims.find((x) => x.claim_id === cur);
    if (!c?.original_claim_id || seen.has(c.original_claim_id)) return cur;
    seen.add(cur);
    cur = c.original_claim_id;
  }
}

/**
 * The coding story from codingQueries' rows, or null when the patient has none. Episodes are Epic's (EPISODE and
 * EPISODE_LINK) with the command center's title and summary; codes are the command center's comparison
 * (p360_coding_code) with every code Epic holds on the patient's accounts and professional charges that the comparison
 * doesn't list added as agreeing; counts are the patient's own open findings, as the patient list counts them.
 */
export function assembleCoding(rows: Record<string, Row[]>, patientId: string, encounters: Row[], links: CodingLinks = CODING_LINKS): CodingBundle | null {
  const episodeRows = rows.codingEpisodes ?? [];
  const findingRows = rows.codingFindings ?? [];
  if (!episodeRows.length && !findingRows.length) return null;
  const linkRows = rows.codingLinks ?? [];
  const related = rows.codingRelated ?? [];
  const encRows = rows.codingEncounters ?? [];
  const recordEncounter = new Map(encounters.map((e) => [str(e.encounter_id), e]));

  // ---- Findings, with their citations
  const citationOf = (c: Row): CodingCitation => ({
    kind: str(c.kind) ?? 'other',
    label: str(c.label) ?? str(c.rule_title) ?? str(c.rule_id) ?? '',
    detail: str(c.detail),
    url: str(c.url),
    library_url: str(c.library_url),
    rule_id: str(c.rule_id),
    rule_version: str(c.rule_version),
    note_id: str(c.note_id),
    start: num(c.span_start),
    end: num(c.span_end),
    quote: str(c.quote),
    transcript_id: str(c.transcript_id),
    turn: num(c.turn),
    result_id: str(c.result_id),
    ts: when(c.result_time),
    value: str(c.value),
  });
  const codeCitations = new Map<string, CodingCitation[]>();
  for (const c of rows.codingCodeCitations ?? []) {
    const list = codeCitations.get(String(c.code_row_id)) ?? [];
    codeCitations.set(String(c.code_row_id), list);
    list.push(citationOf(c));
  }
  const citations = new Map<string, CodingCitation[]>();
  for (const c of rows.codingCitations ?? []) {
    const list = citations.get(String(c.finding_id)) ?? [];
    citations.set(String(c.finding_id), list);
    list.push(citationOf(c));
  }
  const notesOf = new Map((rows.codingFindingNotes ?? []).map((r) => [String(r.finding_id), r]));
  const findings = findingRows.map((f): CodingFinding => {
    const id = String(f.finding_id);
    const said = notesOf.get(id);
    const status = str(f.status) ?? 'open';
    const reasons = parseJson<unknown>(f.critical_reasons_text, null);
    return {
      finding_id: id,
      pat_id: str(f.pat_id) ?? patientId,
      episode_id: str(f.episode_id),
      csn: str(f.csn),
      har: str(f.har),
      claim_id: str(f.claim_id),
      record: str(f.record),
      kind: str(f.kind) ?? 'other',
      kind_label: str(f.kind_label) ?? sentence((str(f.kind) ?? 'other').replace(/_/g, ' ')),
      summary: str(f.summary) ?? '',
      why: str(f.why) ?? str(f.summary) ?? '',
      urgency: str(f.urgency),
      urgency_label: str(f.urgency_label),
      topic: str(f.topic),
      is_inpatient: f.is_inpatient === null || f.is_inpatient === undefined ? null : truthy(f.is_inpatient),
      recovery: num(f.recovery),
      recovery_note: str(f.recovery_note),
      value_coded: str(f.value_coded),
      value_supported: str(f.value_supported),
      review: reviewOf(f.review_json),
      change_kind: changeKinds(f.change_kind)[0] ?? null,
      note_says: str(said?.note_says),
      notes_searched: said?.notes_searched === null || said?.notes_searched === undefined ? null : items(said.notes_searched),
      coded: codeRefs(f.code_coded, f.code_coded_name, f.poa_coded),
      supported: codeRefs(f.code_supported, f.code_supported_name, f.poa_supported),
      critical: truthy(f.critical),
      critical_reasons: Array.isArray(reasons) ? reasons.map(String) : items(f.critical_reasons).map((t) => CRITICAL_REASON[t] ?? t),
      payment_delta: num(f.payment_effect),
      at_risk: num(f.at_risk),
      payment_note: str(f.payment_note),
      from_drg: str(f.from_drg),
      to_drg: str(f.to_drg),
      quality: str(f.quality_effect),
      deadline: iso(f.deadline),
      status,
      status_label: str(f.status_label) ?? FINDING_STATUS[status] ?? sentence(status.replace(/_/g, ' ')),
      is_open: f.is_open === null || f.is_open === undefined ? status === 'open' || status === 'in_progress' : truthy(f.is_open),
      confidence: str(f.confidence),
      epic_action: str(f.epic_action),
      found_by: foundBy(f.found_by),
      account_label: str(f.account_label),
      citations: citations.get(id) ?? [],
      action_ids: items(f.action_ids),
      p360_url: str(f.p360_url),
      ccc_url: str(f.ccc_url) ?? `${links.worklist}?f=${encodeURIComponent(id)}`,
    };
  });
  const open = findings.filter((f) => f.is_open);

  // ---- Episodes and their encounters (this patient's), with the other patient of a pregnancy episode
  const seqOf = (csn: string | null) => num(encRows.find((e) => str(e.csn) === csn)?.seq) ?? 999;
  const codingEncounters: CodingEncounter[] = [];
  const episodes = episodeRows.map((ep): CodingEpisode => {
    const id = String(ep.episode_id);
    const lk = linkRows.filter((l) => str(l.episode_id) === id);
    const csns = uniq<string>([
      ...encRows.filter((e) => str(e.episode_id) === id).map((e) => str(e.csn)),
      ...lk.filter((l) => l.pat_id === patientId).map((l) => str(l.csn)),
    ]).sort((a, z) => seqOf(a) - seqOf(z) || String(recordEncounter.get(a)?.start ?? '').localeCompare(String(recordEncounter.get(z)?.start ?? '')));
    const owner = str(ep.owner_id) ?? patientId;
    // The pair's other patient: through the episode's own links (one episode for both), or its parent or child episode.
    const other = lk.find((l) => l.pat_id !== patientId);
    const parent = related.find((r) => str(r.episode_id) === str(ep.parent_episode_id));
    const child = related.find((r) => str(r.parent_episode_id) === id);
    const linked = other
      ? {
          pat_id: String(other.pat_id),
          name: str(other.name),
          relation: (owner === patientId ? 'newborn' : 'mother') as 'mother' | 'newborn',
          episode_id: id,
          csns: lk.filter((l) => l.pat_id === other.pat_id).map((l) => String(l.csn)),
        }
      : parent || child
        ? {
            pat_id: String((parent ?? child)!.pat_id),
            name: str((parent ?? child)!.name),
            relation: (parent ? 'mother' : 'newborn') as 'mother' | 'newborn',
            episode_id: str((parent ?? child)!.episode_id),
            csns: items((parent ?? child)!.csns),
          }
        : null;
    csns.forEach((csn, i) => {
      const c = encRows.find((e) => str(e.csn) === csn);
      const e = recordEncounter.get(csn);
      const cls = str(e?.encounter_class);
      codingEncounters.push({
        csn,
        episode_id: id,
        har: str(c?.har),
        kind: str(c?.kind) ?? (owner !== patientId ? 'newborn' : cls === 'emergency' ? 'ed' : cls === 'inpatient' ? 'inpatient' : 'clinic'),
        label: str(c?.label) ?? str(e?.description) ?? 'Encounter',
        start: when(e?.start),
        end: when(e?.stop),
        department: str(e?.department),
        provider: str(e?.provider),
        patient_class: str(e?.patient_class),
        seq: num(c?.seq) ?? i + 1,
        account_label: str(c?.account_label),
        setting: str(c?.setting),
        status: str(c?.status) ?? (Number(e?.appt_status) === 1 ? 'planned' : e ? 'completed' : null),
      });
    });
    const mine = open.filter((f) => f.episode_id === id);
    const own = codingEncounters.filter((e) => e.episode_id === id);
    const raw = str(ep.status) ?? (Number(ep.status_c) === 2 ? 'Resolved' : 'Active');
    const status = raw.charAt(0).toUpperCase() + raw.slice(1).replace(/_/g, ' ');
    return {
      episode_id: id,
      pat_id: owner,
      title: owner === patientId ? str(ep.title) ?? sentence(str(ep.epic_name)) : uniq<string>(own.map((e) => e.label)).join(', ') || 'Birth stay',
      kind: owner === patientId ? str(ep.kind) ?? 'inpatient' : 'newborn',
      status,
      clinical_status: Number(ep.status_c) === 1 ? 'Active' : Number(ep.status_c) === 2 ? 'Resolved' : null,
      start: iso(ep.start_date),
      end: iso(ep.end_date),
      next_visit: owner === patientId ? str(ep.next_visit) : null,
      next_visit_date: owner === patientId ? iso(ep.next_visit_date) : null,
      next_visit_csn: owner === patientId ? str(ep.next_visit_csn) : null,
      summary:
        owner === patientId
          ? str(ep.summary)
          : `Linked to ${other?.name ? `${String(other.name)}'s` : "the mother's"} ${(str(ep.title) ?? 'pregnancy').toLowerCase()} episode.`,
      csns,
      hars: uniq<string>(own.map((e) => e.har)),
      open_findings: mine.length,
      critical_findings: mine.filter((f) => f.critical).length,
      payment_effect: findings.filter((f) => f.episode_id === id).reduce((t, f) => t + (f.payment_delta ?? 0), 0),
      linked,
    };
  });
  const episodeOfCsn = (csn: string | null) => codingEncounters.find((e) => e.csn === csn)?.episode_id ?? null;

  // ---- Accounts: hospital accounts (HARs) and professional claims, each with its claims
  const claimRows = rows.codingClaims ?? [];
  const claims = claimRows.filter((c, i) => claimRows.findIndex((x) => x.claim_id === c.claim_id) === i).map((c): CodingClaim => ({
    claim_id: String(c.claim_id),
    form: str(c.form) ?? '',
    status: str(c.status) ?? '',
    billed_on: iso(c.billed_on),
    total: num(c.total),
    frequency: str(c.frequency),
    original_claim_id: str(c.original_claim_id),
    payer: str(c.payer),
    csn: str(c.csn),
    har: str(c.har),
    from: iso(c.from_date),
    to: iso(c.to_date),
    type_of_bill: str(c.type_of_bill),
    note: str(c.note),
    payer_claim_id: str(c.payer_claim_number),
    submitted: iso(c.billed_on),
    accepted: iso(c.accepted_on),
    rejection_reason: null,
    paid_on: iso(c.paid_on),
    paid_amount: num(c.paid_amount),
    denial_reason: str(c.denial_reason),
    expected_billed: null,
    expected_supported: num(c.expected_payment),
    csns: uniq<string>([
      ...claimRows.filter((x) => x.claim_id === c.claim_id).map((x) => str(x.csn)),
      ...(rows.codingProCharges ?? []).filter((x) => str(x.claim_id) === str(c.claim_id)).map((x) => str(x.csn)),
    ]),
    remittances: (rows.codingRemits ?? [])
      .filter((r) => str(r.claim_id) === str(c.claim_id))
      .map((r): CodingRemit => ({
        remit_id: String(r.remit_id ?? ''),
        payer_claim_number: str(r.payer_claim_number),
        paid_on: iso(r.paid_on),
        charged: num(r.charged),
        allowed: num(r.allowed),
        paid: num(r.paid),
        patient_responsibility: num(r.patient_responsibility),
        adjustments: str(r.adjustments),
        remarks: str(r.remarks),
        denial_category: str(r.denial_category),
        note: str(r.note),
      })),
    history: (rows.codingClaimEvents ?? [])
      .filter((e) => str(e.claim_id) === str(c.claim_id))
      .map((e) => ({ ts: when(e.ts), event: claimEvent(str(e.source), str(e.status)), source: str(e.source), note: [str(e.message), str(e.code)].filter(Boolean).join(' · ') || null })),
    scope: str(c.scope),
    scope_note: str(c.scope_note),
  }));
  for (const c of claims) {
    const last = c.remittances?.[c.remittances.length - 1];
    if (last) {
      c.payer_claim_id ??= last.payer_claim_number;
      c.paid_on ??= last.paid_on;
      c.paid_amount ??= last.paid;
      if (last.denial_category) c.denial_reason ??= [last.denial_category, last.adjustments].filter(Boolean).join(': ');
    }
    const rejected = [...(c.history ?? [])].reverse().find((h) => /rejected/i.test(h.event));
    const later = rejected && (c.history ?? []).some((h) => (h.ts ?? '') > (rejected.ts ?? '') && /accepted/i.test(h.event));
    if (rejected && !later) c.rejection_reason = rejected.note;
    c.accepted ??= [...(c.history ?? [])].reverse().find((h) => /277CA accepted/i.test(h.event))?.ts?.slice(0, 10) ?? null;
  }
  const hars = rows.codingHars ?? [];
  const engine = rows.codingAccounts ?? [];
  const drg = (n: Cell | undefined, title: Cell | undefined, weight: Cell | undefined, price: Cell | undefined, severity: Cell | undefined): CodingDrg | null =>
    str(n) ? { drg: String(n), title: str(title), weight: num(weight), price: num(price), severity: str(severity) } : null;
  const paymentOf = (e: Row): NonNullable<CodingAccount['payment']> => ({
    billed: num(e.price_billed),
    supported: num(e.price_supported),
    effect: num(e.payment_effect),
    note: str(e.payment_note),
    recovery: num(e.recovery),
    recovery_note: str(e.recovery_note),
  });
  const accounts: CodingAccount[] = [];
  for (const har of uniq<string>([...hars.map((h) => str(h.har)), ...engine.filter((a) => str(a.account_kind) !== 'professional').map((a) => str(a.har))])) {
    const h = hars.find((x) => str(x.har) === har);
    const e = engine.find((x) => str(x.har) === har && str(x.account_kind) !== 'professional');
    const csns = uniq<string>([str(h?.csn), ...codingEncounters.filter((x) => x.har === har).map((x) => x.csn)]);
    const billed = e ? drg(e.drg_billed, e.drg_billed_title, e.drg_billed_weight, e.price_billed, e.drg_billed_severity) : null;
    accounts.push({
      account_id: har,
      har,
      episode_id: str(e?.episode_id) ?? episodeOfCsn(csns[0] ?? null),
      kind: 'hospital',
      label: str(e?.label) ?? `${str(h?.account_class) ?? 'Hospital'} account`,
      payer: str(e?.payer_name) ?? str(h?.payer),
      payer_kind: str(e?.payer_kind) ?? str(h?.payer_kind),
      csns,
      claims: claims.filter((c) => c.har === har && !/P$/i.test(c.form)),
      drg:
        billed || h?.drg
          ? {
              billed: billed ?? drg(h?.drg, h?.drg_name, h?.drg_weight, null, null),
              supported: e ? drg(e.drg_supported, e.drg_supported_title, e.drg_supported_weight, e.price_supported, e.drg_supported_severity) : null,
              provisional: truthy(e?.drg_provisional),
              note: str(e?.drg_note),
              what_if: whatIf(e?.what_if),
            }
          : null,
      payment: e ? paymentOf(e) : null,
      total_charges: num(h?.total_charges),
      billing_status: str(h?.billing_status),
      scope: str(e?.scope),
      scope_note: str(e?.scope_note),
    });
  }
  const professional = claims.filter((c) => !c.har || /P$/i.test(c.form));
  for (const root of uniq<string>([
    ...engine.filter((a) => str(a.account_kind) === 'professional' && str(a.claim_id)).map((a) => claimRoot(claims, String(a.claim_id))),
    ...professional.map((c) => claimRoot(claims, c.claim_id)),
  ])) {
    const chain = claims.filter((c) => claimRoot(claims, c.claim_id) === root);
    const e = engine.find((a) => str(a.account_kind) === 'professional' && str(a.claim_id) && claimRoot(claims, String(a.claim_id)) === root);
    const csns = uniq<string>(claimRows.filter((c) => chain.some((x) => x.claim_id === c.claim_id)).map((c) => str(c.csn)));
    accounts.push({
      account_id: root,
      har: null,
      episode_id: str(e?.episode_id) ?? episodeOfCsn(csns[0] ?? null),
      kind: 'professional',
      label: str(e?.label) ?? 'Professional claim',
      payer: str(e?.payer_name) ?? chain[0]?.payer ?? null,
      payer_kind: str(e?.payer_kind),
      csns,
      claims: chain,
      drg: null,
      payment: e ? paymentOf(e) : null,
      total_charges: chain[chain.length - 1]?.total ?? null,
      billing_status: chain[chain.length - 1]?.status ?? null,
      scope: str(e?.scope) ?? chain.map((c) => c.scope).find(Boolean) ?? null,
      scope_note: str(e?.scope_note) ?? chain.map((c) => c.scope_note).find(Boolean) ?? null,
    });
  }

  // A claim's expected payment, as billed and as the record supports: its account's, for the account's latest claim.
  for (const a of accounts) {
    const latest = a.claims[a.claims.length - 1];
    if (!latest || !a.payment) continue;
    latest.expected_billed ??= a.payment.billed;
    latest.expected_supported ??= a.payment.supported;
  }

  // Professional charges not on a claim yet (a pended office visit): one account per encounter, with no claim. A
  // visit whose note isn't signed waits for the signature.
  const unclaimed = (rows.codingProCharges ?? []).filter((x) => !str(x.claim_id) && str(x.csn));
  const unsigned = new Set(
    (rows.codingNotes ?? []).filter((r) => str(r.status) && !/^signed$/i.test(String(r.status))).map((r) => str(r.csn))
  );
  const pendedState = (csn: string) => (unsigned.has(csn) ? 'Pending signature' : 'Pended, not on a claim yet');
  for (const csn of uniq<string>(unclaimed.map((x) => str(x.csn)))) {
    if (accounts.some((a) => a.kind === 'professional' && a.csns.includes(csn) && !a.claims.length)) continue;
    const charges = unclaimed.filter((x) => str(x.csn) === csn);
    accounts.push({
      account_id: `PB-${csn}`,
      har: null,
      episode_id: episodeOfCsn(csn),
      kind: 'professional',
      label: 'Professional charges, not on a claim yet',
      payer: null,
      payer_kind: null,
      csns: [csn],
      claims: [],
      drg: null,
      payment: null,
      total_charges: charges.reduce((t, x) => t + (num(x.amount) ?? 0), 0) || null,
      billing_status: pendedState(csn),
    });
  }

  // ---- Codes: the comparison, then what Epic holds that it doesn't list (agreeing). A professional service (CPT or
  // HCPCS) is one row per line of the claim (Stanley's 99232 on two days are two rows); diagnoses are one row per
  // code on each account or claim.
  const code = (c: Partial<CodingCode> & Pick<CodingCode, 'record' | 'family' | 'code'>): CodingCode => ({
    csn: null, har: null, claim_id: null, label: c.code, role: null, line: null, poa: null, poa_supported: null, cc_mcc: null,
    hcc: null, assigned: true, supported: true, finding_id: null, modifiers: null, units: null, date: null, drg_role: null,
    drg_role_note: null, dx: [], line_status: null, line_note: null, tx_id: null, code_row_id: null, on_claim: null,
    claim_ids: items(c.claim_id), claim_ref: null, support_summary: null, support_found_by: null, citations: [], can_add: null,
    can_add_reason: null, blocked_by: null, finding_ids: c.finding_id ? [c.finding_id] : [], change_kinds: [], change_kind: null,
    kind: lineKind(c.family), source_ref: null, seq_supported: null, anesthesia_minutes: null, place_of_service: null,
    revenue_code: null, dx_row_ids: [], service_row_ids: [], ...c,
  });
  const flag = (v: Cell | undefined) => (v === null || v === undefined ? null : truthy(v));
  const compared: CodingCode[] = (rows.codingCodes ?? []).map((c) => {
    // A professional diagnosis lists every claim it is on; the export's claim_id is the first of them.
    const claimIds = items(c.claim_ids).length ? items(c.claim_ids) : items(c.claim_id);
    const rowId = str(c.code_row_id);
    const findingIds = items(c.finding_ids).length ? items(c.finding_ids) : items(c.finding_id).slice(0, 1);
    const kinds = changeKinds(c.change_kind);
    return code({
      csn: str(c.csn), har: str(c.har), claim_id: claimIds.join(',') || null, claim_ids: claimIds,
      record: str(c.record) === 'professional' ? 'professional' : 'hospital',
      family: str(c.family) ?? 'icd10cm', code: str(c.code) ?? '', label: str(c.label) ?? str(c.code) ?? '', role: str(c.role),
      line: num(c.line), poa: str(c.poa), poa_supported: str(c.poa_supported), cc_mcc: str(c.cc_mcc), hcc: str(c.hcc),
      // A revenue line (an account charge with no CPT or HCPCS code) has no code to check: the export leaves supported
      // null, and it reads as agreeing.
      assigned: truthy(c.assigned), supported: c.supported === null && str(c.kind) === 'revenue' ? true : truthy(c.supported),
      finding_id: str(c.finding_id) ?? findingIds[0] ?? null,
      drg_role: str(c.drg_role), drg_role_note: str(c.drg_role_note), date: iso(c.service_date),
      modifiers: items(c.modifiers).join(',') || null, units: num(c.units), tx_id: str(c.tx_id), dx: items(c.dx_pointers),
      line_status: str(c.line_status), line_note: str(c.line_note),
      code_row_id: rowId, on_claim: flag(c.on_claim), claim_ref: str(c.claim_ref), support_summary: str(c.support_summary),
      support_found_by: foundBy(c.support_found_by), citations: rowId ? codeCitations.get(rowId) ?? [] : [],
      can_add: flag(c.can_add), can_add_reason: str(c.can_add_reason), blocked_by: str(c.blocked_by), finding_ids: findingIds,
      change_kinds: kinds, change_kind: kinds.find((k) => k !== 'none') ?? kinds[0] ?? null,
      kind: str(c.kind) ?? lineKind(str(c.family) ?? 'icd10cm'), source_ref: str(c.source_ref), seq_supported: num(c.seq_supported),
      anesthesia_minutes: num(c.anesthesia_minutes), place_of_service: str(c.place_of_service), revenue_code: str(c.revenue_code),
      dx_row_ids: items(c.dx_row_ids), service_row_ids: items(c.service_row_ids),
    });
  });
  const isServiceLine = (c: CodingCode) => c.record === 'professional' && (c.family === 'cpt' || c.family === 'hcpcs');
  const where = (c: CodingCode) => (c.record === 'hospital' ? c.har : c.claim_id ?? c.csn);
  // A code the comparison lists twice is merged (billed if either is, supported if either is), keeping the row that
  // ranks it best (lowest line); service lines merge only when they are the same line (charge, or date).
  const scope = (c: CodingCode) =>
    c.code_row_id ??
    `${c.record}|${where(c)}|${c.family}|${codeKey(c.code)}${isServiceLine(c) ? `|${c.tx_id ?? c.date ?? `l${c.line ?? ''}`}` : ''}`;
  const codes: CodingCode[] = [];
  for (const c of [...compared].sort((a, z) => (a.line ?? 999) - (z.line ?? 999))) {
    const same = codes.find((x) => scope(x) === scope(c));
    if (!same) {
      codes.push(c);
      continue;
    }
    same.assigned ||= c.assigned;
    same.supported ||= c.supported;
    same.finding_id ??= c.finding_id;
    same.poa ??= c.poa;
    same.poa_supported ??= c.poa_supported;
    same.drg_role ??= c.drg_role;
    same.drg_role_note ??= c.drg_role_note;
    if (!same.dx?.length) same.dx = c.dx;
    same.on_claim ??= c.on_claim;
    same.claim_ref ??= c.claim_ref;
    same.support_summary ??= c.support_summary;
    same.support_found_by ??= c.support_found_by;
    if (!same.citations?.length) same.citations = c.citations;
    same.can_add ??= c.can_add;
    same.can_add_reason ??= c.can_add_reason;
    same.blocked_by ??= c.blocked_by;
    same.source_ref ??= c.source_ref;
    same.anesthesia_minutes ??= c.anesthesia_minutes;
    same.place_of_service ??= c.place_of_service;
    same.revenue_code ??= c.revenue_code;
    if (!same.dx_row_ids?.length) same.dx_row_ids = c.dx_row_ids;
    if (!same.service_row_ids?.length) same.service_row_ids = c.service_row_ids;
    if (!same.finding_ids?.length) same.finding_ids = c.finding_ids;
    if (!same.change_kinds?.length) [same.change_kinds, same.change_kind] = [c.change_kinds, c.change_kind];
  }
  codes.sort((a, z) => a.record.localeCompare(z.record) || String(where(a) ?? '').localeCompare(String(where(z) ?? '')) || (a.line ?? 999) - (z.line ?? 999));

  const dxOf = (x: Row) => [1, 2, 3, 4, 5, 6].map((i) => str(x[`dx${i}`])).filter((v): v is string => !!v);
  const epic: CodingCode[] = [
    ...(rows.codingAccountDx ?? []).map((x) =>
      code({ csn: str(x.csn), har: str(x.har), record: 'hospital', family: 'icd10cm', code: str(x.code) ?? '', label: sentence(str(x.label)) || (str(x.code) ?? ''),
             role: num(x.line) === 1 ? 'principal' : 'secondary', line: num(x.line), poa: str(x.poa), poa_supported: str(x.poa) })),
    ...(rows.codingAccountPx ?? []).map((x) =>
      code({ csn: str(x.csn), har: str(x.har), record: 'hospital', family: 'icd10pcs', code: str(x.code) ?? '', label: sentence(str(x.label)) || (str(x.code) ?? ''),
             role: 'procedure', line: num(x.line), date: iso(x.date) })),
    ...(rows.codingAccountCpt ?? []).map((x) =>
      code({ csn: str(x.csn), har: str(x.har), record: 'hospital', family: procFamily(str(x.code) ?? ''), code: str(x.code) ?? '',
             role: isEm(str(x.code) ?? '') ? 'em' : 'procedure', line: num(x.line), modifiers: str(x.modifiers), units: num(x.units), date: iso(x.date) })),
    ...(rows.codingProCharges ?? []).flatMap((x, n) => [
      code({ csn: str(x.csn), claim_id: str(x.claim_id), record: 'professional', family: procFamily(str(x.code) ?? ''), code: str(x.code) ?? '',
             role: isEm(str(x.code) ?? '') ? 'em' : 'procedure', line: n + 1, modifiers: str(x.modifiers) || null, units: num(x.units),
             date: iso(x.date), tx_id: str(x.tx_id), dx: dxOf(x) }),
      ...[1, 2, 3, 4, 5, 6]
        .filter((i) => str(x[`dx${i}`]))
        .map((i) =>
          code({ csn: str(x.csn), claim_id: str(x.claim_id), record: 'professional', family: 'icd10cm', code: String(x[`dx${i}`]),
                 label: sentence(str(x[`dx${i}_name`])) || String(x[`dx${i}`]), role: i === 1 ? 'principal' : 'secondary', line: i, date: iso(x.date) })
        ),
    ]),
  ];
  const titles = new Map<string, string>();
  for (const c of compared) {
    const key = `${c.family}|${codeKey(c.code)}`;
    if (c.label && c.label !== c.code && !titles.has(key)) titles.set(key, c.label);
  }
  // Epic's lines matched to the comparison: a diagnosis or procedure by its code on the account or claim; a service
  // line by its charge, else by code and date, else by code to a comparison line that has no date (each line once).
  const matched = new Set<CodingCode>();
  const findMatch = (c: CodingCode): CodingCode | undefined => {
    const same = (x: CodingCode) =>
      x.record === c.record && x.family === c.family && codeKey(x.code) === codeKey(c.code) &&
      (c.record === 'hospital'
        ? x.har === c.har
        : x.claim_ids?.length && c.claim_id ? x.claim_ids.includes(c.claim_id) : x.csn === c.csn);
    if (!isServiceLine(c)) return codes.find(same);
    const open = codes.filter((x) => same(x) && !matched.has(x));
    return (
      (c.tx_id ? codes.find((x) => same(x) && x.tx_id === c.tx_id) : undefined) ??
      open.find((x) => x.date && x.date === c.date) ??
      open.find((x) => !x.date && !x.tx_id)
    );
  };
  for (const c of epic) {
    if (!c.code) continue;
    const match = findMatch(c);
    if (match) {
      matched.add(match);
      match.assigned = true; // Epic carries it on the account or charge, whatever the comparison says
      if (!match.claim_id && c.claim_id) [match.claim_id, match.claim_ids] = [c.claim_id, [c.claim_id]];
      match.modifiers ??= c.modifiers;
      match.units ??= c.units;
      match.date ??= c.date;
      match.csn ??= c.csn;
      match.tx_id ??= c.tx_id;
      if (!match.dx?.length) match.dx = c.dx;
      if (!match.label || match.label === match.code) match.label = c.label; // a blank title takes Epic's
      continue;
    }
    if (c.record === 'professional') c.on_claim = !!c.claim_id; // a charge is on a claim once one prints it
    // The code set's title, as the comparison gives it, over Epic's display name for the diagnosis record (an EDG name
    // such as "Death due to sepsis" for A41.9).
    c.label = titles.get(`${c.family}|${codeKey(c.code)}`) ?? c.label;
    codes.push(c);
    matched.add(c);
  }

  // A professional code the charges don't carry (a missed one) is on its finding's claim; a code on charges that
  // aren't on a claim yet says why.
  const pendedCsns = new Set(unclaimed.map((x) => String(x.csn)));
  for (const c of codes) {
    if (c.record === 'professional' && !c.claim_id && c.finding_id && c.on_claim === null) {
      c.claim_id = findings.find((f) => f.finding_id === c.finding_id)?.claim_id ?? null;
      c.claim_ids = items(c.claim_id);
    }
    c.claim_state = c.record === 'professional' && !c.claim_id && c.csn && pendedCsns.has(c.csn) ? pendedState(c.csn) : null;
  }

  // ---- What is billed for an episode as a whole: a professional claim the export marks as the episode's, or one that
  // covers more than one of the episode's encounters (the global maternity package: prenatal visits and the delivery).
  for (const ep of episodes) {
    const items: CodingEpisodeItem[] = [];
    for (const a of accounts.filter((x) => x.kind === 'professional' && x.claims.length)) {
      const claim = a.claims[0];
      const covered = (claim.csns ?? a.csns).filter((csn) => ep.csns.includes(csn));
      const marked = (claim.scope ?? a.scope) === 'episode';
      if (!(marked && covered.length) && covered.length < 2) continue;
      const lines = codes.filter((x) => isServiceLine(x) && a.claims.some((cl) => x.claim_ids?.includes(cl.claim_id)));
      const main = lines.find((x) => !/^\d{4}F$/.test(x.code)) ?? lines[0];
      const e = engine.find((x) => str(x.claim_id) === claim.claim_id);
      const own = claimRows.filter((x) => str(x.claim_id) === claim.claim_id);
      const note = claim.scope_note ?? a.scope_note ?? null;
      // The rule the note rests on: its own column, else the "(rule CPT2027-LABOR)" the note names.
      const named = /\(rule ([A-Z0-9][A-Z0-9.-]+)\)/.exec(note ?? '')?.[1] ?? null;
      const ruleId = str(e?.scope_rule_id) ?? own.map((x) => str(x.scope_rule_id)).find(Boolean) ?? named;
      const ruleTitle = str(e?.scope_rule_title) ?? own.map((x) => str(x.scope_rule_title)).find(Boolean) ?? (ruleId ? `Rule ${ruleId}` : null);
      items.push({
        code: main?.code ?? '',
        label: main?.label ?? a.label,
        claim_id: claim.claim_id,
        status: main?.line_status ?? claim.status,
        note: note ?? main?.line_note ?? null,
        source: ruleId ? { label: ruleTitle ?? ruleId, url: `${links.library}?rule=${encodeURIComponent(ruleId)}` } : null,
      });
    }
    ep.items = items;
  }

  // ---- Actions (the export's snapshot; the command center has the live state)
  const actions = (rows.codingActions ?? []).map((a): CodingAction => {
    const ids = items(a.finding_ids);
    const first = str(a.finding_id) ?? ids[0] ?? null;
    return {
      action_id: String(a.action_id),
      finding_id: first,
      finding_ids: ids.length ? ids : first ? [first] : [],
      pat_id: str(a.pat_id) ?? patientId,
      episode_id: str(a.episode_id),
      csn: str(a.csn),
      har: str(a.har),
      claim_id: str(a.claim_id),
      kind: str(a.kind) ?? '',
      kind_label: str(a.epic_action) ?? sentence((str(a.kind) ?? '').replace(/_/g, ' ')),
      title: str(a.title) ?? str(a.summary) ?? '',
      summary: str(a.summary),
      target: str(a.epic_target),
      state: str(a.status) ?? 'drafted',
      state_label: str(a.status_label) ?? sentence(str(a.status) ?? 'drafted'),
      who: str(a.who_acts),
      approver_role: str(a.approver_role),
      tier: str(a.tier),
      dollars: num(a.dollars),
      due: iso(a.due_date),
      drafted: when(a.drafted_ts),
      submitted: when(a.submitted_ts),
      updated: when(a.updated_ts),
      ccc_url: str(a.ccc_url) ?? (first ? `${links.worklist}?f=${encodeURIComponent(first)}` : null),
      query: queryOf(a.query_json),
      simulated: a.simulated === null || a.simulated === undefined ? true : truthy(a.simulated),
      due_label: str(a.due_label),
      due_days_left: num(a.due_days_left),
      epic_step: str(a.epic_step),
      next_step: str(a.next_step),
      depends_on: items(a.depends_on),
      second_review: secondReviewOf(a.second_review),
    };
  });

  // ---- Evidence
  const notes: CodingNote[] = [];
  for (const r of rows.codingNotes ?? []) {
    const id = String(r.note_id);
    const last = notes[notes.length - 1];
    if (last?.note_id === id) {
      last.text += str(r.text) ?? '';
      continue;
    }
    notes.push({
      note_id: id,
      document_id: `NOTE-${id}`,
      csn: str(r.csn) ?? '',
      title: str(r.title) ?? sentence(str(r.kind)) ?? 'Note',
      kind: str(r.kind) ?? 'Note',
      author: properName(str(r.author), 'person'),
      author_role: str(r.author_title) ?? str(r.author_specialty),
      service_from: when(r.service_from),
      signed: when(r.signed),
      status: str(r.status),
      text: str(r.text) ?? '',
    });
  }
  const transcripts: CodingTranscript[] = [];
  for (const r of rows.codingTranscripts ?? []) {
    const id = String(r.transcript_id);
    let t = transcripts.find((x) => x.transcript_id === id);
    if (!t) {
      t = { transcript_id: id, document_id: str(r.document_id), csn: str(r.csn) ?? '', title: str(r.title) ?? 'Ambient recording', start: null, end: null, speakers: [], turns: [] };
      transcripts.push(t);
    }
    const speaker = str(r.speaker) ?? 'Speaker';
    const role = str(r.role) ?? '';
    if (!t.speakers.some((x) => x.id === speaker)) t.speakers.push({ id: speaker, name: speaker, role });
    const ts = when(r.ts);
    t.turns.push({ turn: num(r.turn) ?? t.turns.length + 1, ts, speaker, role, text: str(r.text) ?? '' });
    if (ts && (!t.start || ts < t.start)) t.start = ts;
    if (ts && (!t.end || ts > t.end)) t.end = ts;
  }
  const value = (n: Cell | undefined, text: Cell | undefined) => num(n) ?? (str(text) && /^-?\d+(\.\d+)?$/.test(String(text)) ? Number(text) : str(text));
  const labs = (rows.codingLabs ?? []).map((r): CodingResult => ({
    result_id: String(r.result_id),
    pat_id: str(r.pat_id),
    csn: str(r.csn) ?? '',
    name: sentence(str(r.epic_name)) || (str(r.code) ?? 'Result'),
    ts: when(r.ts),
    value: value(r.value, r.value_text),
    unit: str(r.unit),
    flag: str(r.flag),
    ref_range: str(r.ref_low) || str(r.ref_high) ? `${str(r.ref_low) ?? ''}–${str(r.ref_high) ?? ''}` : null,
  }));
  const vitals = (rows.codingVitals ?? []).map((r): CodingResult => ({
    result_id: String(r.result_id),
    pat_id: str(r.pat_id),
    csn: str(r.csn) ?? '',
    name: VITAL_NAMES[str(r.code) ?? ''] ?? (sentence(str(r.epic_name)) || str(r.display_name) || 'Measurement'),
    ts: when(r.ts),
    value: value(null, r.value_text),
    unit: plainUnit(str(r.unit)),
    flag: null,
    ref_range: null,
  }));
  const meds = (rows.codingMeds ?? []).map((r): CodingMed => ({
    result_id: String(r.result_id),
    pat_id: str(r.pat_id),
    csn: str(r.csn) ?? '',
    ts: when(r.ts),
    name: sentence(str(r.epic_name)) || (str(r.generic_name) ?? 'Medicine'),
    dose: [str(r.dose), str(r.dose_unit)].filter(Boolean).join(' ') || null,
    route: str(r.route),
    action: str(r.action),
    reason: sentence(str(r.reason)) || null,
  }));
  const orders = (rows.codingOrders ?? []).map((r): CodingOrder => ({
    result_id: String(r.result_id),
    pat_id: str(r.pat_id),
    csn: str(r.csn) ?? '',
    ts: when(r.ts),
    kind: str(r.kind) ?? 'Order',
    name: sentence(str(r.name)) || 'Order',
    code: str(r.code),
  }));

  return {
    simulated: true,
    asOf: uniq<string>(episodeRows.map((e) => when(e.as_of))).sort().pop() ?? null,
    worklistBase: links.worklist,
    libraryBase: links.library,
    episodes,
    encounters: codingEncounters,
    accounts,
    codes,
    findings,
    actions,
    notes,
    transcripts,
    labs,
    vitals,
    meds,
    orders,
    counts: { open: open.length, critical: open.filter((f) => f.critical).length },
  };
}

/* ================================================================== one document */

export function documentSql(d: Dialect, n: Names): { doc: string; facts: string } {
  const s = sqlNames(n);
  const id = param(d, 'doc');
  return {
    doc: `
SELECT di.DocumentId AS document_id, di.DocumentType AS type, di.Title AS title, di.Format AS format,
       di.IsScanned AS scanned, di.PAT_ID AS patient_id, di.Mrn AS mrn, di.AccessionNumber AS accession,
       di.StudyInstanceUID AS study_uid, di.ServiceDateTime AS date, di.DocumentDateTime AS signed,
       di.AuthorName AS author, di.Department AS department, di.Campus AS campus, di.OneLakePath AS path,
       di.GroundTruthTextPath AS text_path, di.SizeBytes AS bytes, di.Words AS words
FROM ${timed(d, n, 'document_index')} di WHERE di.DocumentId = ${id}`,
    facts: `
SELECT f.FactNumber AS n, f.FactType AS type, f.Text AS text, f.Code AS code, f.Value AS value, f.Unit AS unit,
       f.Site AS site, f.Laterality AS laterality, f.System AS code_system
FROM ${s.docs}.document_facts f WHERE f.DocumentId = ${id} ORDER BY f.FactNumber`,
  };
}

/** The DICOM files of one series in the archive, for viewers that read DICOM in the browser. */
export function seriesFilesSql(d: Dialect, n: Names): string {
  const s = sqlNames(n);
  return `
SELECT i.SOPInstanceUID AS sop_uid, i.InstanceNumber AS instance_number, i.ImagePositionZ AS z, i.StoragePath AS path,
       i.FileSizeBytes AS bytes, i.NumberOfFrames AS frames, i.TotalPixelMatrixColumns AS width, i.TotalPixelMatrixRows AS height,
       i.SOPClassName AS sop_class, i.ImageType AS image_type, i.TransferSyntaxUID AS transfer_syntax
FROM ${s.pacs}.Instance i
JOIN ${s.pacs}.Series se ON se.SeriesKey = i.SeriesKey
JOIN ${s.pacs}.Study st ON st.StudyKey = se.StudyKey
JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey
WHERE se.SeriesInstanceUID = ${param(d, 'series')} AND pp.PatientID = ${param(d, 'mrn')}
ORDER BY i.ImagePositionZ, i.InstanceNumber`;
}

/* ================================================================== one oncology research patient (TCGA) */

/**
 * The fifteen TCGA patients imported from the reference app keep its three silos and schemas: the registry and
 * synthetic primary care (Bronze_Oncology_Clinical), the tumour genome (Bronze_Oncology_Genomics) and the slides and
 * scans (Bronze_Oncology_Imaging). These are the reference app's queries, pointed at those items.
 */
export function researchQueries(d: Dialect, n: Names): QueryDef[] {
  const s = sqlNames(n);
  const id = param(d, 'id');
  const where = `WHERE patient_id = ${id}`;
  const q = (qid: string, source: SourceId, table: string, sql: string): QueryDef => ({ id: qid, sources: [source], tables: [table], sql });
  return [
    {
      id: 'header',
      sources: ['oncology', 'genomics', 'research_imaging'],
      tables: ['patient', 'molecular_profile', 'pathology_slide', 'radiology_study', 'radiology_series', 'observation'],
      sql: `
SELECT p.patient_id, p.display_name, p.cancer_type, p.stage, p.vital_status,
       m.subtype, m.tmb, m.tmb_percentile, m.msi_status, m.mutation_count,
       sl.width, sl.height, sl.tile_count, sl.raw_bytes AS slide_raw_bytes,
       (SELECT COUNT(*) FROM ${s.rimg}.pathology_slide x WHERE x.patient_id = p.patient_id) AS slide_count,
       (SELECT COUNT(*) FROM ${s.rimg}.radiology_study r WHERE r.patient_id = p.patient_id) AS radiology_studies,
       (SELECT SUM(raw_bytes) FROM ${s.rimg}.radiology_series r WHERE r.patient_id = p.patient_id) AS radiology_raw_bytes,
       (SELECT COUNT(*) FROM ${s.onc}.observation o WHERE o.patient_id = p.patient_id) AS observations
FROM ${s.onc}.patient p                                               -- oncology registry
JOIN ${s.gen}.molecular_profile m ON m.patient_id = p.patient_id      -- tumour genomics
JOIN ${s.rimg}.pathology_slide sl ON sl.patient_id = p.patient_id AND sl.role = 'diagnostic'  -- research imaging
WHERE p.patient_id = ${id}`,
    },
    q('patient', 'oncology', 'patient', `SELECT * FROM ${s.onc}.patient ${where}`),
    q('index', 'p360', 'p360_patient', `SELECT * FROM ${s.p360}.p360_patient ${where}`),
    q('diagnoses', 'oncology', 'diagnosis', `SELECT * FROM ${s.onc}.diagnosis ${where} ORDER BY day`),
    q('treatments', 'oncology', 'treatment', `SELECT * FROM ${s.onc}.treatment ${where} ORDER BY start_day`),
    q('followUps', 'oncology', 'follow_up', `SELECT * FROM ${s.onc}.follow_up ${where} ORDER BY day`),
    q('biomarkers', 'oncology', 'biomarker_test', `SELECT * FROM ${s.onc}.biomarker_test ${where} ORDER BY day`),
    q('observations', 'oncology', 'observation',
      `SELECT date, encounter_id, category, name, value, value_text, units, source, synthetic FROM ${s.onc}.observation ${where} ORDER BY date`),
    q('encounters', 'oncology', 'encounter',
      `SELECT encounter_id, start, stop, duration_minutes, encounter_class, description, reason, provider, provider_specialty,
              organization, payer, total_cost, payer_coverage FROM ${s.onc}.encounter ${where} ORDER BY start`),
    q('conditions', 'oncology', 'condition',
      `SELECT encounter_id, onset, resolved, description, source, synthetic FROM ${s.onc}.condition ${where} ORDER BY onset`),
    q('medications', 'oncology', 'medication',
      `SELECT encounter_id, start, stop, description, reason, dispenses, total_cost FROM ${s.onc}.medication ${where} ORDER BY start`),
    q('immunizations', 'oncology', 'immunization', `SELECT encounter_id, date, description FROM ${s.onc}.immunization ${where} ORDER BY date`),
    q('allergies', 'oncology', 'allergy', `SELECT encounter_id, onset, description, category, reaction, severity FROM ${s.onc}.allergy ${where}`),
    q('procedures', 'oncology', 'procedure', `SELECT encounter_id, date, description, reason FROM ${s.onc}."procedure" ${where} ORDER BY date`),
    q('careplans', 'oncology', 'careplan', `SELECT encounter_id, start, stop, description, reason FROM ${s.onc}.careplan ${where} ORDER BY start`),
    q('report', 'oncology', 'pathology_report', `SELECT * FROM ${s.onc}.pathology_report ${where} ORDER BY part`),
    q('summary', 'oncology', 'patient_summary', `SELECT * FROM ${s.onc}.patient_summary ${where}`),
    q('profile', 'genomics', 'molecular_profile', `SELECT * FROM ${s.gen}.molecular_profile ${where}`),
    q('drivers', 'genomics', 'somatic_mutation',
      `SELECT gene, protein_change, mutation_type, variant_type, chromosome, start_pos, vaf FROM ${s.gen}.somatic_mutation ${where} AND is_driver_gene = 1 ORDER BY vaf DESC`),
    q('mutationPositions', 'genomics', 'somatic_mutation', `SELECT chromosome, start_pos, mutation_type FROM ${s.gen}.somatic_mutation ${where}`),
    q('mutationCounts', 'genomics', 'somatic_mutation',
      `SELECT mutation_type, COUNT(*) AS n FROM ${s.gen}.somatic_mutation ${where} GROUP BY mutation_type ORDER BY n DESC`),
    q('segments', 'genomics', 'copy_number_segment', `SELECT chromosome, start_pos, end_pos, segment_mean FROM ${s.gen}.copy_number_segment ${where}`),
    q('copyNumber', 'genomics', 'gene_copy_number', `SELECT gene, alteration, "call", is_driver_gene FROM ${s.gen}.gene_copy_number ${where}`),
    q('expression', 'genomics', 'gene_expression', `SELECT gene, z_score FROM ${s.gen}.gene_expression ${where}`),
    q('immuneCells', 'genomics', 'immune_cell_fraction', `SELECT cell_type, fraction FROM ${s.gen}.immune_cell_fraction ${where}`),
    {
      id: 'reference',
      sources: ['genomics'],
      tables: ['cohort_reference', 'molecular_profile'],
      sql: `SELECT r.metric, r.n, r.quantiles_json FROM ${s.gen}.cohort_reference r
            JOIN ${s.gen}.molecular_profile m ON m.cohort_study = r.cohort_study WHERE m.patient_id = ${id}`,
    },
    q('slides', 'research_imaging', 'pathology_slide', `SELECT * FROM ${s.rimg}.pathology_slide ${where} ORDER BY sort_order`),
    q('radiologyStudies', 'research_imaging', 'radiology_study', `SELECT * FROM ${s.rimg}.radiology_study ${where} ORDER BY date`),
    q('radiologySeries', 'research_imaging', 'radiology_series', `SELECT * FROM ${s.rimg}.radiology_series ${where} ORDER BY date`),
  ];
}

export function assembleResearch(rows: Record<string, Row[]>, access: PatientBundle['access'], provenance: Provenance): PatientBundle {
  const report = rows.report;
  const reportRow = report[0] ?? null;
  const slides = rows.slides;
  const profile = rows.profile[0];
  const genome: Genome | undefined = profile && {
    barcode: String(profile.patient_id),
    cancer: str(rows.patient[0]?.cancer_type) ?? 'same-type',
    slideSeriesUid: null,
    profile,
    drivers: rows.drivers,
    mutationMap: mutationMap(rows.mutationPositions),
    mutationCounts: rows.mutationCounts,
    segments: rows.segments,
    copyNumber: rows.copyNumber,
    expression: rows.expression,
    immuneCells: rows.immuneCells,
    reference: rows.reference,
  };
  return {
    source: 'research',
    patient: rows.patient[0],
    index: rows.index[0] ?? null,
    header: rows.header[0] ?? {},
    diagnoses: rows.diagnoses,
    treatments: rows.treatments,
    followUps: rows.followUps,
    biomarkers: rows.biomarkers,
    observations: rows.observations,
    encounters: rows.encounters,
    conditions: rows.conditions,
    medications: rows.medications,
    immunizations: rows.immunizations,
    allergies: rows.allergies,
    procedures: rows.procedures,
    careplans: rows.careplans,
    report: {
      text: report.map((r) => String(r.report_text ?? '')).join(''),
      pdfPath: reportRow?.pdf_path ? String(reportRow.pdf_path) : null,
      pdfBytes: typeof reportRow?.pdf_bytes === 'number' ? reportRow.pdf_bytes : null,
      gdcFileId: reportRow?.gdc_file_id ? String(reportRow.gdc_file_id) : null,
      source: reportRow?.text_source ? String(reportRow.text_source) : null,
    },
    summary: rows.summary[0] ?? null,
    ...genomeFields(genome),
    genomes: genome ? [genome] : [],
    slide: slides.find((r) => r.role === 'diagnostic') ?? slides[0] ?? null,
    slides,
    radiologyStudies: rows.radiologyStudies,
    radiologySeries: rows.radiologySeries,
    studies: [],
    nodules: [],
    documents: [],
    visitDiagnoses: [],
    cohorts: [],
    showcase: [],
    coding: null,
    access,
    provenance,
  };
}

/* ================================================================== counts across patients (Ask's query_records) */

export type QuerySpec = {
  subject: string;
  filters?: [string, string, Cell | Cell[]][];
  group_by?: string[];
  measure?: string;
  patient_ids?: string[];
  order?: 'asc' | 'desc';
  limit?: number;
};

/** Each subject is a row source with whitelisted fields (name -> SQL expression). */
function subjects(d: Dialect, n: Names): Record<string, { from: string; fields: Record<string, string> }> {
  const s = sqlNames(n);
  const pid = 'p.PAT_ID';
  // Each sequenced tumour's patient: a hospital patient through the slide crosswalk, or the research patient itself.
  const tumours = `(SELECT patient_id, tcga_barcode, 'hospital' AS source FROM ${s.p360}.p360_genome
     UNION ALL SELECT patient_id, patient_id, 'research' FROM ${s.p360}.p360_patient WHERE source = 'research')`;
  const study = (m: string) => `REPLACE(${m}.cohort_study, '_tcga_pan_can_atlas_2018', '')`;
  return {
    patients: {
      from: `${s.p360}.p360_patient x`,
      fields: {
        patient_id: 'x.patient_id', sex: 'x.sex', age: 'x.age', deceased: 'CASE WHEN x.death_date IS NULL THEN 0 ELSE 1 END',
        cancers: 'x.cancers', demo: 'CASE WHEN x.demo_order IS NULL THEN 0 ELSE 1 END', source: 'x.source',
        ct_online: 'x.ct_online', nodules: 'x.nodules', largest_nodule_mm: 'x.largest_nodule_mm', mr_online: 'x.mr_online',
        xray_online: 'x.xray_online', slides_online: 'x.slides_online', scanned_documents: 'x.scanned_documents',
        visits: 'x.visits', lab_results: 'x.lab_results', conditions: 'x.conditions',
      },
    },
    conditions: {
      from: `${s.clarity}.PROBLEM_LIST pl JOIN ${s.clarity}.CLARITY_EDG e ON e.DX_ID = pl.DX_ID`,
      fields: {
        patient_id: 'pl.PAT_ID', name: 'e.DX_NAME', icd10: 'e.CURRENT_ICD10_LIST', onset_year: 'YEAR(pl.NOTED_DATE)',
        active: 'CASE WHEN pl.RESOLVED_DATE IS NULL THEN 1 ELSE 0 END',
      },
    },
    medications: {
      from: `${s.clarity}.ORDER_MED o JOIN ${s.clarity}.CLARITY_MEDICATION m ON m.MEDICATION_ID = o.MEDICATION_ID`,
      fields: {
        patient_id: 'o.PAT_ID', name: 'm.NAME', generic: 'm.GENERIC_NAME', class: 'm.THERA_CLASS',
        pharm_class: 'm.PHARM_CLASS', start_year: 'YEAR(COALESCE(o.START_DATE, o.ORDERING_DATE))',
      },
    },
    labs: {
      from: `${timed(d, n, 'ORDER_RESULTS')} r JOIN ${s.clarity}.CLARITY_COMPONENT c ON c.COMPONENT_ID = r.COMPONENT_ID
             LEFT JOIN ${s.clarity}.ZC_RESULT_FLAG f ON f.RESULT_FLAG_C = r.RESULT_FLAG_C`,
      fields: {
        patient_id: 'r.PAT_ID', test: 'c.NAME', loinc: 'c.LOINC_CODE', value: 'r.ORD_NUM_VALUE',
        unit: 'r.REFERENCE_UNIT', year: 'YEAR(r.RESULT_TIME)', flag: 'f.NAME',
      },
    },
    visits: {
      from: `${s.clarity}.PAT_ENC e LEFT JOIN ${s.clarity}.ZC_DISP_ENC_TYPE t ON t.DISP_ENC_TYPE_C = e.ENC_TYPE_C
             LEFT JOIN ${s.clarity}.CLARITY_DEP d ON d.DEPARTMENT_ID = e.DEPARTMENT_ID`,
      fields: { patient_id: 'e.PAT_ID', type: 't.NAME', year: 'YEAR(e.CONTACT_DATE)', department: 'd.DEPARTMENT_NAME' },
    },
    studies: {
      from: `${s.pacs}.Study st JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey
             JOIN ${s.clarity}.PATIENT p ON p.PAT_MRN_ID = pp.PatientID`,
      fields: {
        patient_id: pid, modality: 'st.ModalitiesInStudy', description: 'st.StudyDescription', year: 'YEAR(st.StudyDateTime)',
        online: "CASE WHEN st.InstanceAvailability = 'ONLINE' THEN 1 ELSE 0 END", body_part: 'st.BodyPartExamined',
      },
    },
    nodules: {
      from: `${s.pacs}.NoduleFinding nf JOIN ${s.pacs}.Study st ON st.StudyKey = nf.StudyKey
             JOIN ${s.pacs}.Patient pp ON pp.PatientKey = st.PatientKey JOIN ${s.clarity}.PATIENT p ON p.PAT_MRN_ID = pp.PatientID`,
      fields: {
        patient_id: pid, diameter_mm: 'nf.DiameterMM', volume_mm3: 'nf.VolumeMM3', lobe: 'nf.Lobe', texture: 'nf.Texture',
        margin: 'nf.Margin', malignancy: 'nf.MalignancyScore', spiculation: 'nf.SpiculationScore', readers: 'nf.ReaderCount',
        year: 'YEAR(st.StudyDateTime)',
      },
    },
    documents: {
      from: `${timed(d, n, 'document_index')} di`,
      fields: {
        patient_id: 'di.PAT_ID', type: 'di.DocumentType', title: 'di.Title',
        scanned: 'CASE WHEN di.IsScanned = 1 THEN 1 ELSE 0 END', year: 'YEAR(di.ServiceDateTime)',
      },
    },
    genomes: {
      from: `${s.gen}.molecular_profile m JOIN ${tumours} g ON g.tcga_barcode = m.patient_id`,
      fields: {
        patient_id: 'g.patient_id', tcga_case: 'm.patient_id', cancer: study('m'), subtype: 'm.subtype', tmb: 'm.tmb',
        tmb_percentile: 'm.tmb_percentile', msi: 'm.msi_status', genome_altered: 'm.fraction_genome_altered',
        aneuploidy: 'm.aneuploidy_score', hrd: 'm.hrd_score', mutations: 'm.mutation_count',
        leukocyte_fraction: 'm.leukocyte_fraction', source: 'g.source',
      },
    },
    mutations: {
      from: `${s.gen}.somatic_mutation sm JOIN ${s.gen}.molecular_profile m ON m.patient_id = sm.patient_id
             JOIN ${tumours} g ON g.tcga_barcode = sm.patient_id`,
      fields: {
        patient_id: 'g.patient_id', tcga_case: 'sm.patient_id', cancer: study('m'), gene: 'sm.gene', protein_change: 'sm.protein_change',
        type: 'sm.mutation_type', driver: 'CASE WHEN sm.is_driver_gene = 1 THEN 1 ELSE 0 END', vaf: 'sm.vaf', source: 'g.source',
      },
    },
    copy_number: {
      from: `${s.gen}.gene_copy_number cn JOIN ${s.gen}.molecular_profile m ON m.patient_id = cn.patient_id
             JOIN ${tumours} g ON g.tcga_barcode = cn.patient_id`,
      fields: {
        patient_id: 'g.patient_id', tcga_case: 'cn.patient_id', cancer: study('m'), gene: 'cn.gene', call: 'cn."call"',
        driver: 'CASE WHEN cn.is_driver_gene = 1 THEN 1 ELSE 0 END', source: 'g.source',
      },
    },
  };
}

const OPS = new Set(['=', '!=', '>', '>=', '<', '<=', 'like', 'in']);

/** A structured query as SQL with parameters, or an error that tells the model what it may use. */
export function querySql(d: Dialect, n: Names, q: QuerySpec): { sql: string; params: Record<string, string | number> } | { error: string } {
  const subj = subjects(d, n)[q.subject];
  if (!subj) return { error: `subject must be one of ${Object.keys(subjects(d, n)).join(', ')}` };
  const fields = subj.fields;
  const field = (f: string) => fields[f];
  const params: Record<string, string | number> = {};
  let k = 0;
  const p = (v: Cell) => {
    const name = `p${k++}`;
    // Flags are 0 or 1 in every field, and models write them as true and false.
    params[name] = typeof v === 'number' ? v : typeof v === 'boolean' ? (v ? 1 : 0) : /^(true|false)$/i.test(String(v)) ? (/^true$/i.test(String(v)) ? 1 : 0) : String(v ?? '');
    return param(d, name);
  };
  const where: string[] = [];
  for (const f of q.filters ?? []) {
    if (!Array.isArray(f) || f.length < 3) return { error: 'each filter is [field, op, value]' };
    const [name, rawOp, value] = f;
    const op = String(rawOp).toLowerCase();
    if (!field(name)) return { error: `unknown field '${name}' for ${q.subject}; fields: ${Object.keys(fields).join(', ')}` };
    if (!OPS.has(op)) return { error: `op must be one of ${[...OPS].join(' ')}` };
    if (op === 'in') {
      const list = Array.isArray(value) ? value : [value as Cell];
      if (!list.length) return { error: "'in' needs a list" };
      where.push(`${field(name)} IN (${list.slice(0, 200).map((v) => p(v)).join(', ')})`);
    } else if (op === 'like') {
      where.push(like(d, field(name), p(`%${String(value).replace(/[%_]/g, '')}%`)));
    } else {
      where.push(`${field(name)} ${op === '!=' ? '<>' : op} ${p(value as Cell)}`);
    }
  }
  if (q.patient_ids?.length) where.push(`${field('patient_id')} IN (${q.patient_ids.slice(0, 200).map((v) => p(v)).join(', ')})`);
  const groups = (q.group_by ?? []).slice(0, 3);
  for (const g of groups) if (!field(g)) return { error: `unknown group_by field '${g}'; fields: ${Object.keys(fields).join(', ')}` };
  const m = q.measure || 'count_patients';
  let measure: string;
  if (m === 'count_patients') measure = `COUNT(DISTINCT ${field('patient_id')})`;
  else if (m === 'count_rows') measure = 'COUNT(*)';
  else {
    const [fn, f] = m.split(':');
    if (!['avg', 'min', 'max', 'sum'].includes(fn) || !f || !field(f)) return { error: 'measure is count_patients, count_rows, avg:<field>, min:<field>, max:<field> or sum:<field>' };
    measure = `${fn.toUpperCase()}(${fn === 'avg' ? `CAST(${field(f)} AS FLOAT)` : field(f)})`;
  }
  const limit = Math.min(200, Math.max(1, Math.floor(q.limit ?? 50)));
  const select = [...groups.map((g) => `${field(g)} AS ${g}`), `${measure} AS value`].join(', ');
  const sql = `SELECT ${select}
FROM ${subj.from}
${where.length ? `WHERE ${where.join('\n  AND ')}` : ''}
${groups.length ? `GROUP BY ${groups.map(field).join(', ')}` : ''}
ORDER BY value ${q.order === 'asc' ? 'ASC' : 'DESC'}${groups.length ? `, ${groups.map(field).join(', ')}` : ''}
${page(d, 0, limit)}`;
  return { sql, params };
}
