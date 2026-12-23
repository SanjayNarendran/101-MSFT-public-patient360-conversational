// @vitest-environment node
/**
 * The coding queries (record.ts codingQueries) run in DuckDB over a small mother-and-newborn story, and the bundle
 * they assemble: episodes with the linked patient, codes (the comparison plus what Epic holds), findings with their
 * citations and how they were found, note text joined from its lines, transcripts, and the counts the list shows.
 */
import { DuckDBInstance } from '@duckdb/node-api';
import { beforeAll, describe, expect, it } from 'vitest';

import { codingQueries, DEFAULT_NAMES, epicQueries, searchSql, type Cell, type Row } from '../../rayfin/functions/src/record';

const N = DEFAULT_NAMES;
const C = `${N.clarity}.dbo`;
const P = `${N.p360}.dbo`;
const D = `${N.documents}.dbo`;

const SETUP = `
CREATE TABLE ${C}.PATIENT AS SELECT * FROM (VALUES ('Z1009001', 'Alyssa', 'Moretz'), ('Z1009002', 'Baby', 'Moretz')) t(PAT_ID, PAT_FIRST_NAME, PAT_LAST_NAME);
CREATE TABLE ${C}.PAT_ENC AS SELECT * FROM (VALUES
  (9100000005::BIGINT, 'Z1009001', DATE '2026-12-01', 'IPD5'), (9100000006::BIGINT, 'Z1009002', DATE '2026-12-02', 'IPD6'),
  (9100000008::BIGINT, 'Z1009001', DATE '2026-11-10', NULL)) t(PAT_ENC_CSN_ID, PAT_ID, CONTACT_DATE, INPATIENT_DATA_ID);
CREATE TABLE ${C}.EPISODE AS SELECT * FROM (VALUES (91000004::BIGINT, 'Z1009001', 'PREGNANCY', 1, DATE '2026-04-01', NULL::DATE),
  (91000005::BIGINT, 'Z1009002', 'Newborn stay', 2, DATE '2026-12-02', DATE '2026-12-05'))
  t(EPISODE_ID, PAT_LINK_ID, NAME, STATUS_C, START_DATE, END_DATE);
CREATE TABLE ${C}.EPISODE_LINK AS SELECT * FROM (VALUES (91000004::BIGINT, 1, 9100000008::BIGINT, 'Z1009001'),
  (91000004::BIGINT, 2, 9100000005::BIGINT, 'Z1009001'), (91000005::BIGINT, 1, 9100000006::BIGINT, 'Z1009002'))
  t(EPISODE_ID, LINE, PAT_ENC_CSN_ID, PAT_ID);
CREATE TABLE ${C}.ZC_ACCT_BASECLS_HA AS SELECT * FROM (VALUES (1, 'Inpatient')) t(ACCT_BASECLS_HA_C, NAME);
CREATE TABLE ${C}.ZC_ACCT_BILLSTS_HA AS SELECT * FROM (VALUES (3, 'Final coded')) t(ACCT_BILLSTS_HA_C, NAME);
CREATE TABLE ${C}.CLARITY_EPM AS SELECT * FROM (VALUES ('P1', 'Medicaid plan', 'Medicaid')) t(PAYOR_ID, PAYOR_NAME, FINANCIAL_CLASS_NAME);
CREATE TABLE ${C}.CLARITY_DRG AS SELECT * FROM (VALUES ('D786', '786', 'Cesarean section with MCC')) t(DRG_ID, DRG_NUMBER, DRG_NAME);
CREATE TABLE ${C}.HSP_ACCOUNT AS SELECT * FROM (VALUES (7300000005::BIGINT, 'Z1009001', 9100000005::BIGINT, 1,
  TIMESTAMP '2026-12-01 22:10', TIMESTAMP '2026-12-04 11:00', 'P1', 25000.0, 'D786', 1.9, '14', 3))
  t(HSP_ACCOUNT_ID, PAT_ID, PRIM_ENC_CSN_ID, ACCT_BASECLS_HA_C, ADM_DATE_TIME, DISCH_DATE_TIME, PRIMARY_PAYOR_ID, TOT_CHGS,
    FINAL_DRG_ID, BILL_DRG_WEIGHT, BILL_DRG_MDC_VAL, ACCT_BILLSTS_HA_C);
CREATE TABLE ${C}.CLARITY_EDG AS SELECT * FROM (VALUES (1, 'Severe pre-eclampsia, third trimester', 'O14.13'),
  (2, 'Postpartum hemorrhage', 'O72.1'), (3, 'Encounter for cesarean delivery', 'O82')) t(DX_ID, DX_NAME, CURRENT_ICD10_LIST);
CREATE TABLE ${C}.ZC_DX_POA AS SELECT * FROM (VALUES ('1', 'Yes', 'Y'), ('2', 'No', 'N')) t(DX_POA_C, NAME, ABBR);
CREATE TABLE ${C}.HSP_ACCT_DX_LIST AS SELECT * FROM (VALUES (7300000005::BIGINT, 1, 1::BIGINT, '1'), (7300000005::BIGINT, 2, 3::BIGINT, NULL))
  t(HSP_ACCOUNT_ID, LINE, DX_ID, FINAL_DX_POA_C);
CREATE TABLE ${C}.CL_ICD_PX AS SELECT * FROM (VALUES ('PX1', 'Extraction of products of conception, low', '10D00Z1')) t(ICD_PX_ID, ICD_PX_NAME, REF_BILL_CODE);
CREATE TABLE ${C}.HSP_ACCT_PX_LIST AS SELECT * FROM (VALUES (7300000005::BIGINT, 1, 'PX1', DATE '2026-12-02')) t(HSP_ACCOUNT_ID, LINE, FINAL_ICD_PX_ID, PROC_DATE);
CREATE TABLE ${C}.HSP_ACCT_CPT_CODES (HSP_ACCOUNT_ID BIGINT, LINE INTEGER, CPT_CODE VARCHAR, CPT_CODE_DATE DATE, CPT_MODIFIERS VARCHAR, CPT_QUANTITY DOUBLE);
CREATE TABLE ${C}.CLARITY_SER AS SELECT * FROM (VALUES ('S1', 'OKAFOR, ADAEZE', 'MD', 'Obstetrics')) t(PROV_ID, PROV_NAME, CLINICIAN_TITLE, SPECIALTY);
CREATE TABLE ${C}.ARPB_TRANSACTIONS AS SELECT * FROM (VALUES ('T1', 'Z1009001', 9100000005::BIGINT, 'C5-837P-01', 'submitted', 1, DATE '2026-12-02',
  '59514', NULL, NULL, NULL, NULL, 1.0, 1800.0, 1::BIGINT, NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, 'S1'),
  ('T3', 'Z1009001', 9100000008::BIGINT, 'C5-837P-01', 'pending', 1, DATE '2026-11-10', '0500F', NULL, NULL, NULL, NULL, 1.0, 0.0, 1::BIGINT, NULL::BIGINT,
   NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, 'S1'),
  ('T2', 'Z1009001', 9100000008::BIGINT, NULL, 'pended', 1, DATE '2026-11-10', '99213', NULL, NULL, NULL, NULL, 1.0, 180.0, 1::BIGINT, NULL::BIGINT,
   NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, NULL::BIGINT, 'S1'))
  t(TX_ID, PATIENT_ID, PAT_ENC_CSN_ID, CLAIM_PRINT_ID, CHARGE_STATUS, TX_TYPE_C, SERVICE_DATE, CPT_CODE, MODIFIER_ONE, MODIFIER_TWO, MODIFIER_THREE,
    MODIFIER_FOUR, PROCEDURE_QUANTITY, AMOUNT, PRIMARY_DX_ID, DX_TWO_ID, DX_THREE_ID, DX_FOUR_ID, DX_FIVE_ID, DX_SIX_ID, SERV_PROVIDER_ID);
CREATE TABLE ${C}.HSP_CLAIM_PRINT AS SELECT * FROM (VALUES
  ('C5-837I-01', '837I', 'held', NULL::DATE, 25000.0, '1', NULL, 'P1', 9100000005::BIGINT, 7300000005::BIGINT, 'Z1009001', DATE '2026-12-01', DATE '2026-12-04', '0111', NULL, 'S1'),
  ('C5-837P-01', '837P', 'rejected', DATE '2026-12-08', 1800.0, '1', NULL, 'P1', 9100000005::BIGINT, NULL::BIGINT, 'Z1009001', DATE '2026-12-02', DATE '2026-12-02', NULL, NULL, 'S1'),
  ('C5-837P-02', '837P', 'submitted', DATE '2026-12-12', 1800.0, '7', 'C5-837P-01', 'P1', 9100000005::BIGINT, NULL::BIGINT, 'Z1009001', DATE '2026-12-02', DATE '2026-12-02', NULL, 'Replacement', 'S1'))
  t(CLAIM_PRINT_ID, CLAIM_FORM, CLAIM_STATUS, SUBMIT_DATE, TOT_CHGS, CLM_FREQ_CODE, ORIGINAL_CLAIM_PRINT_ID, PAYOR_ID, PAT_ENC_CSN_ID,
    HSP_ACCOUNT_ID, PAT_ID, FROM_DATE, TO_DATE, TYPE_OF_BILL, NOTE, BILLING_PROV_ID);
CREATE TABLE ${C}.HNO_INFO AS SELECT * FROM (VALUES ('910000001', 'Z1009001', 9100000005::BIGINT, 'Progress Notes', 'Postpartum day 1',
  TIMESTAMP '2026-12-03 08:00', TIMESTAMP '2026-12-03 09:30', 'Signed', 'S1'),
  ('910000002', 'Z1009001', 9100000008::BIGINT, 'Progress Notes', 'Prenatal visit, 28 weeks', TIMESTAMP '2026-11-10 09:00', NULL, 'Incomplete', 'S1')) t(NOTE_ID, PAT_ID, PAT_ENC_CSN_ID, NOTE_TYPE, NOTE_TITLE,
  DATE_OF_SERVIC_DTTM, SIGNED_DTTM, NOTE_STATUS, CURRENT_AUTHOR_ID);
CREATE TABLE ${C}.HNO_NOTE_TEXT AS SELECT * FROM (VALUES ('910000001', 2, 'blood loss 1,400 mL.'), ('910000001', 1, 'Quantitative '),
  ('910000002', 1, 'Draft.'))
  t(NOTE_ID, LINE, NOTE_TEXT);
CREATE TABLE ${C}.CLARITY_COMPONENT AS SELECT * FROM (VALUES (910000001, 'HEMOGLOBIN', '718-7', 'g/dL')) t(COMPONENT_ID, NAME, LOINC_CODE, DEFAULT_UNIT);
CREATE TABLE ${C}.ZC_RESULT_FLAG AS SELECT * FROM (VALUES (1, 'Low')) t(RESULT_FLAG_C, NAME);
CREATE TABLE ${C}.ORDER_RESULTS AS SELECT * FROM (VALUES (910000010::BIGINT, 1, 'Z1009001', 9100000005::BIGINT, 910000001,
  TIMESTAMP '2026-12-02 06:00', '7.1', 7.1, 'g/dL', '12', '16', 1)) t(ORDER_PROC_ID, LINE, PAT_ID, PAT_ENC_CSN_ID, COMPONENT_ID,
  RESULT_TIME, ORD_VALUE, ORD_NUM_VALUE, REFERENCE_UNIT, REFERENCE_LOW, REFERENCE_HIGH, RESULT_FLAG_C);
CREATE TABLE ${C}.IP_FLWSHT_REC AS SELECT * FROM (VALUES ('F5', 'IPD5', 'Z1009001')) t(FSD_ID, INPATIENT_DATA_ID, PAT_ID);
CREATE TABLE ${C}.IP_FLO_GP_DATA AS SELECT * FROM (VALUES ('5', 'BLOOD PRESSURE', 'BP', 'mm[Hg]', '8480-6/8462-4')) t(FLO_MEAS_ID, FLO_MEAS_NAME, DISP_NAME, UNITS, LOINC_CODE);
CREATE TABLE ${C}.IP_FLWSHT_MEAS AS SELECT * FROM (VALUES ('F5', 1, '5', TIMESTAMP '2026-12-01 22:15', '168/112')) t(FSD_ID, LINE, FLO_MEAS_ID, RECORDED_TIME, MEAS_VALUE);
CREATE TABLE ${C}.CLARITY_MEDICATION AS SELECT * FROM (VALUES (910000001, 'MAGNESIUM SULFATE 4 G IV', 'magnesium sulfate'),
  (910000002, 'NIFEDIPINE 30 MG ER TAB', 'nifedipine')) t(MEDICATION_ID, NAME, GENERIC_NAME);
CREATE TABLE ${C}.ORDER_MED AS SELECT * FROM (VALUES (910000020::BIGINT, 'Z1009001', 9100000005::BIGINT, 910000001, DATE '2026-12-01', 'MAGNESIUM SULFATE'),
  (910000021::BIGINT, 'Z1009001', 9100000005::BIGINT, 910000002, DATE '2026-12-04', 'NIFEDIPINE'),
  (910000022::BIGINT, 'Z1009001', 9100000005::BIGINT, 999, DATE '2026-12-02', 'PACKED RED BLOOD CELLS'),
  -- Prescriptions on an encounter outside the episode: the cited one shows, the other doesn't.
  (910000023::BIGINT, 'Z1009001', 200284201::BIGINT, 910000002, DATE '2026-11-01', 'NIFEDIPINE'),
  (910000024::BIGINT, 'Z1009001', 200284202::BIGINT, 910000002, DATE '2026-11-02', 'NIFEDIPINE'))
  t(ORDER_MED_ID, PAT_ID, PAT_ENC_CSN_ID, MEDICATION_ID, ORDERING_DATE, DESCRIPTION);
CREATE TABLE ${C}.ORDER_DX_MED (ORDER_MED_ID BIGINT, LINE INTEGER, DX_ID INTEGER);
CREATE TABLE ${C}.ZC_MAR_RSLT AS SELECT * FROM (VALUES (1, 'Given')) t(RESULT_C, NAME);
CREATE TABLE ${C}.MAR_ADMIN_INFO AS SELECT * FROM (VALUES (910000020::BIGINT, 1, TIMESTAMP '2026-12-01 22:30', 1, '4', 'g', 'IV'),
  (910000022::BIGINT, 1, TIMESTAMP '2026-12-02 06:30', 1, '1', 'unit', 'IV'))
  t(ORDER_MED_ID, LINE, TAKEN_TIME, MAR_ACTION_C, SIG, DOSE_UNIT, ROUTE);
CREATE TABLE ${C}.ZC_ORDER_TYPE AS SELECT * FROM (VALUES (1, 'Procedures')) t(ORDER_TYPE_C, NAME);
CREATE TABLE ${C}.CLARITY_EAP AS SELECT * FROM (VALUES (910000001, '59514')) t(PROC_ID, PROC_CODE);
CREATE TABLE ${C}.ORDER_PROC AS SELECT * FROM (VALUES (910000030::BIGINT, 'Z1009001', 9100000005::BIGINT, 910000001, 'CESAREAN DELIVERY', 1,
  DATE '2026-12-02', NULL::TIMESTAMP, TIMESTAMP '2026-12-02 04:40')) t(ORDER_PROC_ID, PAT_ID, PAT_ENC_CSN_ID, PROC_ID, DESCRIPTION,
  ORDER_TYPE_C, ORDERING_DATE, ORDER_INST, PROC_START_TIME);
CREATE TABLE ${P}.p360_coding_episode AS SELECT * FROM (VALUES
  (91000004::BIGINT, 'Z1009001', 'Pregnancy', 'pregnancy', NULL::BIGINT, 'Active', 'Preeclampsia, cesarean and hemorrhage.',
   TIMESTAMP '2026-12-15 07:00', '9100000008,9100000005'),
  (91000005::BIGINT, 'Z1009002', 'Newborn stay', 'newborn', 91000004::BIGINT, 'Active', 'Born by cesarean at 34 weeks.',
   TIMESTAMP '2026-12-15 07:00', '9100000006'))
  t(episode_id, pat_id, name, kind, parent_episode_id, status, summary, as_of, csns);
CREATE TABLE ${P}.p360_coding_encounter AS SELECT * FROM (VALUES
  (9100000008::BIGINT, 'Z1009001', 91000004::BIGINT, NULL::BIGINT, 'prenatal', 'Prenatal visit', 1),
  (9100000005::BIGINT, 'Z1009001', 91000004::BIGINT, 7300000005::BIGINT, 'delivery', 'Delivery stay', 2),
  (9100000006::BIGINT, 'Z1009002', 91000005::BIGINT, 7300000006::BIGINT, 'newborn', 'Birth stay', 1))
  t(pat_enc_csn_id, pat_id, episode_id, hsp_account_id, kind, label, seq);
CREATE TABLE ${P}.p360_coding_account AS SELECT * FROM (VALUES (7300000005::BIGINT, NULL, 'Z1009001', 91000004::BIGINT, 'hospital',
  'Delivery stay', 'Medicaid plan', 'Medicaid', '786', 'Cesarean section with MCC', 1.9, 'MCC', '786', 'Cesarean section with MCC', 1.9, 'MCC',
  11000.0, 11000.0, 0.0, NULL)) t(hsp_account_id, claim_id, pat_id, episode_id, account_kind, label, payer_name, payer_kind, drg_billed,
  drg_billed_title, drg_billed_weight, drg_billed_severity, drg_supported, drg_supported_title, drg_supported_weight,
  drg_supported_severity, price_billed, price_supported, payment_effect, payment_note);
CREATE TABLE ${P}.p360_coding_code AS SELECT * FROM (VALUES
  ('Z1009001', 9100000005::BIGINT, 7300000005::BIGINT, NULL::VARCHAR, 'hospital', 'icd10cm', 'O14.13', 'Severe preeclampsia', 'principal', 1, 'Y', 'Y', NULL, NULL, true, true, NULL),
  ('Z1009001', 9100000005::BIGINT, 7300000005::BIGINT, NULL, 'hospital', 'icd10cm', 'O72.1', 'Bleeding after delivery', 'secondary', 3, NULL, 'N', 'CC', NULL, false, true, 'c5-f01'),
  ('Z1009001', 9100000005::BIGINT, 7300000005::BIGINT, NULL, 'hospital', 'icd10pcs', '10D00Z1', 'Low cervical cesarean', 'procedure', 1, NULL, NULL, NULL, NULL, true, true, NULL),
  ('Z1009001', 9100000005::BIGINT, NULL::BIGINT, NULL, 'professional', 'cpt', '59514', 'Cesarean delivery only', 'procedure', 1, NULL, NULL, NULL, NULL, false, true, NULL),
  ('Z1009001', 9100000005::BIGINT, 7300000005::BIGINT, NULL, 'hospital', 'icd10pcs', '10D00Z1', 'Extraction of products of conception', 'secondary', 101, NULL, NULL, NULL, NULL, true, false, NULL))
  t(pat_id, pat_enc_csn_id, hsp_account_id, claim_id, record, family, code, label, role, line, poa, poa_supported, cc_mcc, hcc, assigned, supported, finding_id);
CREATE TABLE ${P}.p360_coding_finding AS SELECT * FROM (VALUES
  ('c5-f01', 'Z1009001', 91000004::BIGINT, 9100000005::BIGINT, 7300000005::BIGINT, NULL, 'facility_claim', 'documented_not_coded',
   'Documented, not coded', NULL, NULL, 'O72.1', 'Bleeding after delivery', NULL, 'N', true, 'payment,quality', NULL, 1450.0, NULL,
   'The DRG moves up', '786', '786', 'PC-02', DATE '2026-12-18', 'Hemorrhage missing.', 'The note documents 1,400 mL.', 'open', NULL,
   true, 'high', 'Coding work queue item', 'c5-a01',
   '{"path": "ai_reader+rules", "model": "reader-1", "prompt_version": "p3", "rules": [{"rule_id": "GL-ADDITIONAL-DIAGNOSES", "version": "FY2027"}], "checks": ["quote matches the signed note word for word"], "text": "The AI reader quoted the note."}'),
  ('c5-f02', 'Z1009001', 91000004::BIGINT, 9100000005::BIGINT, 7300000005::BIGINT, NULL, 'facility_claim', 'poa', 'POA', NULL, NULL,
   NULL, NULL, NULL, NULL, false, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'Fixed.', 'Fixed.', 'resolved', 'Resolved',
   false, NULL, NULL, NULL, NULL),
  ('c5-f03', 'Z1009002', 91000005::BIGINT, 9100000006::BIGINT, 7300000006::BIGINT, NULL, 'birth_certificate', 'record_mismatch', 'Record differs',
   NULL, NULL, NULL, NULL, NULL, NULL, true, 'deadline', '["Filing deadline within 7 days"]', NULL, NULL, NULL, NULL, NULL, NULL, NULL,
   'Birth weight differs.', 'The worksheet says 2,100 g.', 'in_progress', 'In progress', true, NULL, 'Birth certificate worksheet fix', NULL, NULL))
  t(finding_id, pat_id, episode_id, pat_enc_csn_id, hsp_account_id, claim_id, record, kind, kind_label, code_coded, code_coded_name,
    code_supported, code_supported_name, poa_coded, poa_supported, critical, critical_reasons, critical_reasons_text, payment_effect,
    at_risk, payment_note, from_drg, to_drg, quality_effect, deadline, summary, why, status, status_label, is_open, confidence,
    epic_action, action_ids, found_by);
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN account_label VARCHAR;
UPDATE ${P}.p360_coding_finding SET account_label = 'Hospital account 7300000005' WHERE finding_id = 'c5-f01';
ALTER TABLE ${P}.p360_coding_encounter ADD COLUMN account_label VARCHAR;
UPDATE ${P}.p360_coding_encounter SET account_label = 'Billed by the physician group on a professional claim; no hospital account'
  WHERE pat_enc_csn_id = 9100000008;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN p360_url VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN ccc_url VARCHAR;
CREATE TABLE ${P}.p360_coding_citation AS SELECT * FROM (VALUES
  ('c5-f01', 2, 'note', 'Postpartum day 1', 'blood loss 1,400 mL', NULL, NULL, '910000001', 13, 32, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
  ('c5-f01', 1, 'guideline', 'ICD-10-CM Section III', NULL, NULL, 'Monitored and treated.', NULL, NULL, NULL, NULL, NULL, NULL, NULL,
   'GL-ADDITIONAL-DIAGNOSES', 'FY2027', 'Reporting additional diagnoses', NULL),
  ('c5-f01', 3, 'lab', 'Hemoglobin 7.1', NULL, '7.1', NULL, NULL, NULL, NULL, NULL, NULL, '910000010-1', TIMESTAMP '2026-12-02 06:00', NULL, NULL, NULL, NULL),
  ('c5-f03', 1, 'med', 'Red cells given to the mother', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, '910000022-1', NULL, NULL, NULL, NULL, NULL))
  t(finding_id, seq, kind, label, quote, value, detail, note_id, span_start, span_end, transcript_id, turn, result_id, result_time,
    rule_id, rule_version, rule_title, url);
CREATE TABLE ${P}.p360_coding_action AS SELECT * FROM (VALUES ('c5-a01', 'c5-f01', '["c5-f01"]', 'Z1009001', 91000004::BIGINT, 9100000005::BIGINT,
  7300000005::BIGINT, NULL, 'coding_change', 'Coding work queue item', 'Epic coding work queue', 'Add O72.1', NULL, 'drafted',
  'Waiting for approval', 'Coding lead', 'Coding lead', 'approve', 1450.0, DATE '2026-12-18', TIMESTAMP '2026-12-15 07:00', NULL::TIMESTAMP,
  TIMESTAMP '2026-12-15 07:00', NULL)) t(action_id, finding_id, finding_ids, pat_id, episode_id, pat_enc_csn_id, hsp_account_id, claim_id,
  kind, epic_action, epic_target, title, summary, status, status_label, who_acts, approver_role, tier, dollars, due_date, drafted_ts,
  submitted_ts, updated_ts, ccc_url);
-- The coding-director review's columns (scripts/33 adds each as null when an export has none).
ALTER TABLE ${P}.p360_coding_encounter ADD COLUMN setting VARCHAR;
ALTER TABLE ${P}.p360_coding_encounter ADD COLUMN status VARCHAR;
UPDATE ${P}.p360_coding_encounter SET setting = CASE WHEN kind = 'prenatal' THEN 'outpatient' ELSE 'inpatient' END;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN drg_provisional BOOLEAN;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN drg_note VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN what_if VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN recovery DOUBLE;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN recovery_note VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN scope VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN scope_note VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN scope_rule_id VARCHAR;
ALTER TABLE ${P}.p360_coding_account ADD COLUMN scope_rule_title VARCHAR;
UPDATE ${P}.p360_coding_account SET drg_provisional = true, drg_note = 'Waiting for the anemia query',
  what_if = '[{"label": "If anemia is documented", "drg": "787", "title": "Cesarean section with CC", "weight": 1.1, "price": 12397.2}]';
ALTER TABLE ${P}.p360_coding_code ADD COLUMN drg_role VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN drg_role_note VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN service_date DATE;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN modifiers VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN units INTEGER;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN tx_id VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN dx_pointers VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN line_status VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN line_note VARCHAR;
UPDATE ${P}.p360_coding_code SET drg_role = 'principal' WHERE code = 'O14.13';
UPDATE ${P}.p360_coding_code SET drg_role = 'cc', drg_role_note = 'A CC for the cesarean DRG' WHERE code = 'O72.1';
INSERT INTO ${P}.p360_coding_code (pat_id, pat_enc_csn_id, record, family, code, label, role, line, assigned, supported, service_date, modifiers,
  dx_pointers, line_status, line_note)
  VALUES ('Z1009001', 9100000005, 'professional', 'cpt', '59514', 'Cesarean delivery only', 'procedure', 2, true, true, DATE '2026-12-03', '["22"]',
  'O14.13', 'flagged', 'Flagged for review: a second cesarean line on the next day');
-- Round 3: every code line with its id, claim, support and evidence.
ALTER TABLE ${P}.p360_coding_code ADD COLUMN code_row_id VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN on_claim BOOLEAN;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN claim_ref VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN support_summary VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN support_found_by VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN can_add BOOLEAN;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN can_add_reason VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN change_kind VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN kind VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN source_ref VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN finding_ids VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN blocked_by VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN claim_ids VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN seq_supported INTEGER;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN anesthesia_minutes INTEGER;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN place_of_service VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN revenue_code VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN dx_row_ids VARCHAR;
ALTER TABLE ${P}.p360_coding_code ADD COLUMN service_row_ids VARCHAR;
ALTER TABLE ${P}.p360_coding_citation ADD COLUMN library_url VARCHAR;
UPDATE ${P}.p360_coding_code SET code_row_id = 'k-9100000005-hospital-O14.13', on_claim = true, claim_id = 'C5-837I-01',
  claim_ref = 'Diagnosis 1 (principal)', support_summary = 'The admission H&P documents severe preeclampsia.',
  support_found_by = '{"path": "ai_reader+rules", "text": "The AI reader quoted the H&P; the rules coded it."}'
  WHERE code = 'O14.13' AND record = 'hospital';
UPDATE ${P}.p360_coding_code SET code_row_id = 'k-9100000005-hospital-O721', on_claim = false, can_add = false,
  can_add_reason = 'Waits for the answer to the query', change_kind = 'none,add', finding_ids = 'c5-f01,c5-f02',
  source_ref = 'finding:c5-f01', seq_supported = 2 WHERE code = 'O72.1';
INSERT INTO ${P}.p360_coding_code (pat_id, pat_enc_csn_id, claim_id, claim_ids, record, family, code, label, role, line, assigned,
  supported, code_row_id, on_claim, claim_ref, kind, source_ref) VALUES ('Z1009001', 9100000005, 'C5-837P-01', 'C5-837P-01,C5-837P-02',
  'professional', 'icd10cm', 'O14.13', 'Severe preeclampsia', 'principal', 1, true, true, 'k-9100000005-professional-O1413', true,
  'Lines 1 and 2', 'dx', 'pro_charge:910000071#dx1');
INSERT INTO ${P}.p360_coding_code (pat_id, pat_enc_csn_id, claim_id, record, family, code, label, role, line, assigned, supported,
  code_row_id, on_claim, kind, service_date, anesthesia_minutes) VALUES ('Z1009001', 9100000005, 'C5-837P-02', 'professional', 'cpt',
  '01967', 'Neuraxial labor analgesia', 'procedure', 1, true, true, 'k-9100000005-professional-01967-T9', true, 'service',
  DATE '2026-12-02', 565);
UPDATE ${P}.p360_coding_code SET place_of_service = '21', dx_row_ids = 'k-9100000005-professional-O1413' WHERE code = '01967';
UPDATE ${P}.p360_coding_code SET service_row_ids = 'k-9100000005-professional-01967-T9' WHERE code_row_id = 'k-9100000005-professional-O1413';
-- A revenue line: an account charge with no CPT or HCPCS code, so nothing to check (supported is null).
INSERT INTO ${P}.p360_coding_code (pat_id, pat_enc_csn_id, hsp_account_id, claim_id, record, family, code, label, role, line, assigned,
  supported, code_row_id, on_claim, claim_ref, kind, revenue_code, line_note) VALUES ('Z1009001', 9100000005, 7300000005, 'C5-837I-01',
  'hospital', 'revenue', '0722', 'Delivery room', NULL, 5, true, NULL, 'k-9100000005-hospital-0722-T8', true, 'Line 5', 'revenue',
  '0722', 'Delivery room on 12/02');
-- A candidate: what the open query's answer would add. Neither billed nor supported yet, and it waits for the query.
INSERT INTO ${P}.p360_coding_code (pat_id, pat_enc_csn_id, hsp_account_id, record, family, code, label, role, assigned, supported,
  code_row_id, on_claim, can_add, can_add_reason, blocked_by, kind, source_ref) VALUES ('Z1009001', 9100000005, 7300000005,
  'hospital', 'icd10cm', 'D62', 'Acute posthemorrhagic anemia', 'secondary', false, false, 'k-9100000005-hospital-D62', false,
  false, 'Waits for the answer to the query', 'c5-f01', 'dx', 'finding:c5-f01');
CREATE TABLE ${P}.p360_coding_code_citation (code_row_id VARCHAR, seq INTEGER, kind VARCHAR, label VARCHAR, quote VARCHAR,
  value VARCHAR, detail VARCHAR, note_id VARCHAR, span_start INTEGER, span_end INTEGER, transcript_id VARCHAR, turn INTEGER,
  result_id VARCHAR, result_time TIMESTAMP, rule_id VARCHAR, rule_version VARCHAR, rule_title VARCHAR, url VARCHAR,
  library_url VARCHAR);
INSERT INTO ${P}.p360_coding_code_citation (code_row_id, seq, kind, label, quote, note_id, span_start, span_end) VALUES
  ('k-9100000005-hospital-O14.13', 1, 'note', 'Postpartum day 1', 'blood loss 1,400 mL', '910000001', 13, 32);
INSERT INTO ${P}.p360_coding_code_citation (code_row_id, seq, kind, label, value, result_id, result_time) VALUES
  ('k-9100000005-hospital-O14.13', 2, 'lab', 'Hemoglobin 7.1', '7.1', '910000010-1', TIMESTAMP '2026-12-02 06:00');
INSERT INTO ${P}.p360_coding_code_citation (code_row_id, seq, kind, label, detail, rule_id, rule_version, rule_title, library_url) VALUES
  ('k-9100000005-hospital-O14.13', 3, 'guideline', 'ICD-10-CM I.C.15', 'Preeclampsia in childbirth', 'GL-I.C.15', 'FY2027',
   'Pregnancy, childbirth and the puerperium', 'http://127.0.0.1:8774/#/library?rule=GL-I.C.15');
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN change_kind VARCHAR;
INSERT INTO ${P}.p360_coding_citation (finding_id, seq, kind, label, result_id) VALUES ('c5-f01', 9, 'med', 'Nifedipine prescription', '910000023');
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN note_says VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN notes_searched VARCHAR;
UPDATE ${P}.p360_coding_finding SET note_says = 'Blood loss 1,400 mL; no anemia named', notes_searched = '["910000002"]'
  WHERE finding_id = 'c5-f01';
UPDATE ${P}.p360_coding_finding SET change_kind = 'add' WHERE finding_id = 'c5-f01';
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN urgency VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN value_coded VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN value_supported VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN review_json VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN urgency_label VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN is_inpatient BOOLEAN;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN recovery DOUBLE;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN recovery_note VARCHAR;
ALTER TABLE ${P}.p360_coding_finding ADD COLUMN topic VARCHAR;
UPDATE ${P}.p360_coding_finding SET topic = 'Birth certificate: maternal transfusion' WHERE finding_id = 'c5-f03';
UPDATE ${P}.p360_coding_finding SET urgency_label = 'Goes out tonight', is_inpatient = true, recovery = -1160.0,
  recovery_note = 'The plan pays 80% of the allowed amount.' WHERE finding_id = 'c5-f01';
UPDATE ${P}.p360_coding_account SET recovery = -1160.0, recovery_note = 'The plan pays 80% of the allowed amount.';
UPDATE ${P}.p360_coding_finding SET review_json = '{"if_high": "99285", "if_moderate": "99284"}' WHERE finding_id = 'c5-f02';
UPDATE ${P}.p360_coding_finding SET urgency = 'The claim is set to go out tonight', value_coded = 'G1P1', value_supported = 'G1P0' WHERE finding_id = 'c5-f01';
ALTER TABLE ${P}.p360_coding_action ADD COLUMN query_json VARCHAR;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN simulated BOOLEAN;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN due_label VARCHAR;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN due_days_left INTEGER;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN epic_step VARCHAR;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN next_step VARCHAR;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN depends_on VARCHAR;
ALTER TABLE ${P}.p360_coding_action ADD COLUMN second_review VARCHAR;
-- An open episode: the pregnancy stays active through its postpartum care, with the next visit planned.
ALTER TABLE ${P}.p360_coding_episode ADD COLUMN next_visit VARCHAR;
ALTER TABLE ${P}.p360_coding_episode ADD COLUMN next_visit_date DATE;
ALTER TABLE ${P}.p360_coding_episode ADD COLUMN next_visit_csn BIGINT;
UPDATE ${P}.p360_coding_episode SET next_visit = 'Postpartum visit planned 20 Jan 2027', next_visit_date = DATE '2027-01-20',
  next_visit_csn = 9100000062 WHERE episode_id = 91000004;
UPDATE ${P}.p360_coding_action SET second_review = '{"required": true, "reason": "The correction raises expected payment by $1,450.00.",
  "role": "Coding supervisor", "first_approval": {"by": "R. Ito", "ts": "2026-12-15T09:10:00", "via": "worklist", "claim_id": "C5-837I-01"},
  "done": false, "label": "Needs second review"}';
UPDATE ${P}.p360_coding_action SET epic_step = 'Assign the codes in the coding work queue', depends_on = 'c5-a00';
UPDATE ${P}.p360_coding_action SET simulated = true, due_label = 'Due 18 Dec', due_days_left = 3, query_json = '{"title": "Anemia", "to": {"prov_id": "S1",
  "name": "Dr. Okafor"}, "question": "Which anemia?", "indicators": [{"text": "Hemoglobin 7.1", "source": "Lab"}], "options": ["Acute blood loss anemia",
  "Other"], "text": "To: Dr. Okafor"}';
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN PAYER_CLAIM_NUMBER VARCHAR;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN ACCEPTED_DATE DATE;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN PAID_DATE DATE;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN PAID_AMT DOUBLE;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN EXPECTED_PAYMENT DOUBLE;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN DENIAL_REASON VARCHAR;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN SCOPE VARCHAR;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN SCOPE_NOTE VARCHAR;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN SCOPE_RULE_ID VARCHAR;
ALTER TABLE ${C}.HSP_CLAIM_PRINT ADD COLUMN SCOPE_RULE_TITLE VARCHAR;
UPDATE ${C}.HSP_CLAIM_PRINT SET SCOPE = 'episode', SCOPE_NOTE = 'Billed once for prenatal care, delivery and postpartum care. CPT 2027 retires the package (rule CPT2027-LABOR).'
  WHERE CLAIM_PRINT_ID = 'C5-837P-01';
CREATE TABLE ${C}.CL_RMT_CLM_INFO AS SELECT * FROM (VALUES ('R1', 'C5-837P-02', 'AHC2634599', DATE '2026-12-14', 1800.0, 1200.0, 1150.0, 50.0,
  'CO-45 contractual adjustment $600.00; PR-2 coinsurance $50.00', NULL, NULL, 'Paid under the contract'))
  t(IMAGE_ID, CLAIM_PRINT_ID, ICN, PAYMENT_DATE, CLAIM_CHRG_AMT, ALLOWED_AMT, CLAIM_PAID_AMT, PAT_RESP_AMT, CARC_TEXT, RARC_TEXT, DENIAL_CATEGORY, NOTE);
CREATE TABLE ${P}.p360_coding_claim_event AS SELECT * FROM (VALUES
  ('C5-837P-01', 1, TIMESTAMP '2026-12-08 19:00', 'Epic', 'submitted', NULL, 'Sent in the nightly batch'),
  ('C5-837P-01', 2, TIMESTAMP '2026-12-08 19:01', 'Clearinghouse 999', 'accepted', 'IK5*A', 'The file passed the X12 syntax check'),
  ('C5-837P-01', 3, TIMESTAMP '2026-12-09 02:00', 'Payer 277CA', 'rejected', 'A7:21', 'Missing the date of the last menstrual period'),
  ('C5-837P-02', 1, TIMESTAMP '2026-12-12 19:00', 'Epic', 'submitted', NULL, NULL),
  ('C5-837P-02', 2, TIMESTAMP '2026-12-13 02:00', 'Payer 277CA', 'accepted', 'A2:20', 'Accepted for processing'))
  t(claim_id, seq, ts, source, status, code, message);
CREATE TABLE ${D}.document_index AS SELECT * FROM (VALUES ('AMB-910000050', 'Prenatal visit, 28 weeks')) t(DocumentId, Title);
CREATE TABLE ${D}.ambient_transcript AS SELECT * FROM (VALUES
  ('AMB-910000050', '910000050', 'Z1009001', 9100000008::BIGINT, 2, '2026-11-10T09:01:10', 'Alyssa Moretz', 'patient', 'My feet are swollen.'),
  ('AMB-910000050', '910000050', 'Z1009001', 9100000008::BIGINT, 1, '2026-11-10T09:01:00', 'Dr. Okafor', 'clinician', 'How are you feeling?'))
  t(DocumentId, TranscriptId, PAT_ID, PAT_ENC_CSN_ID, Turn, TurnTime, Speaker, Role, Text);
`;

let db: DuckDBInstance;

async function rows(sql: string, params: Record<string, string>): Promise<Row[]> {
  const c = await db.connect();
  try {
    const used = Object.fromEntries(Object.entries(params).filter(([k]) => sql.includes(`$${k}`)));
    const r = await c.runAndReadAll(sql, used);
    return r.getRowObjectsJS().map((o) =>
      Object.fromEntries(Object.entries(o).map(([k, v]): [string, Cell] => {
        if (typeof v === 'bigint') return [k, Number(v)];
        if (v instanceof Date) return [k, v.toISOString().slice(0, 19)];
        return [k, (v ?? null) as Cell];
      }))
    );
  } finally {
    c.closeSync();
  }
}

async function bundle(patientId: string) {
  const out: Record<string, Row[]> = {};
  for (const q of codingQueries('duckdb', N)) out[q.id] = await rows(q.sql, { id: patientId });
  return out;
}

beforeAll(async () => {
  db = await DuckDBInstance.create(':memory:');
  const c = await db.connect();
  for (const [cat, schema] of [[N.clarity, 'dbo'], [N.p360, 'dbo'], [N.documents, 'dbo']]) {
    await c.run(`ATTACH ':memory:' AS "${cat}"`);
    await c.run(`CREATE SCHEMA "${cat}"."${schema}"`);
  }
  await c.run(SETUP);
  c.closeSync();
});

describe('coding queries', () => {
  it('assemble the mother\'s episode, accounts, codes, findings and evidence', async () => {
    const { assembleCoding } = await import('../../rayfin/functions/src/record');
    const r = await bundle('Z1009001');
    const coding = assembleCoding(r, 'Z1009001', [])!;
    expect(coding.simulated).toBe(true);
    expect(coding.asOf).toBe('2026-12-15T07:00:00');
    const [ep] = coding.episodes;
    expect(ep).toMatchObject({ episode_id: '91000004', pat_id: 'Z1009001', title: 'Pregnancy', kind: 'pregnancy', csns: ['9100000008', '9100000005'] });
    expect(ep).toMatchObject({
      start: '2026-04-01', end: null, next_visit: 'Postpartum visit planned 20 Jan 2027', next_visit_date: '2027-01-20', next_visit_csn: '9100000062',
      clinical_status: 'Active',
    });
    expect(ep.linked).toEqual({ pat_id: 'Z1009002', name: 'Baby Moretz', relation: 'newborn', episode_id: '91000005', csns: ['9100000006'] });
    expect(ep).toMatchObject({ open_findings: 1, critical_findings: 1, hars: ['7300000005'] });

    const hospital = coding.accounts.find((a) => a.kind === 'hospital')!;
    expect(hospital).toMatchObject({ har: '7300000005', payer: 'Medicaid plan', billing_status: 'Final coded', total_charges: 25000 });
    expect(hospital.drg?.billed).toMatchObject({ drg: '786', price: 11000, severity: 'MCC' });
    expect(hospital.claims.map((c) => c.claim_id)).toEqual(['C5-837I-01']);
    // An office visit's charges that aren't on a claim yet: a professional account of their own, with no claim.
    expect(coding.accounts.find((a) => a.account_id === 'PB-9100000008')).toMatchObject({
      har: null, kind: 'professional', claims: [], csns: ['9100000008'], total_charges: 180, billing_status: 'Pending signature', episode_id: '91000004',
    });
    // Claims: what happened to each, from the claim, remittance and history tables.
    const global = coding.accounts.find((a) => a.account_id === 'C5-837P-01')!.claims[0];
    expect(global).toMatchObject({ csns: ['9100000005', '9100000008'], submitted: '2026-12-08', accepted: null, scope: 'episode',
      rejection_reason: 'Missing the date of the last menstrual period · A7:21' });
    expect(global.history!.map((h) => h.event)).toEqual(['837 submitted', '999 accepted', '277CA rejected']);
    const replacement = coding.accounts.find((a) => a.account_id === 'C5-837P-01')!.claims[1];
    expect(replacement).toMatchObject({ claim_id: 'C5-837P-02', accepted: '2026-12-13', payer_claim_id: 'AHC2634599', paid_on: '2026-12-14', paid_amount: 1150, rejection_reason: null });
    expect(replacement.remittances![0]).toMatchObject({ allowed: 1200, paid: 1150, patient_responsibility: 50, adjustments: 'CO-45 contractual adjustment $600.00; PR-2 coinsurance $50.00' });
    // The global package is the episode's item, with its sourced note.
    expect(coding.episodes[0].items).toEqual([{
      code: '59514', label: 'Cesarean delivery only', claim_id: 'C5-837P-01', status: 'rejected',
      note: 'Billed once for prenatal care, delivery and postpartum care. CPT 2027 retires the package (rule CPT2027-LABOR).',
      source: { label: 'Rule CPT2027-LABOR', url: 'http://127.0.0.1:8774/#/library?rule=CPT2027-LABOR' },
    }]);
    const pro = coding.accounts.find((a) => a.kind === 'professional' && a.claims.length)!;
    expect(pro.account_id).toBe('C5-837P-01');
    expect(pro.claims.map((c) => c.claim_id)).toEqual(['C5-837P-01', 'C5-837P-02']);

    const code = (c: string, record = 'hospital') => coding.codes.filter((x) => x.code === c && x.record === record);
    expect(code('O14.13')).toHaveLength(1); // in the comparison and in Epic: listed once
    expect(code('O72.1')[0]).toMatchObject({ assigned: false, supported: true, finding_id: 'c5-f01', poa_supported: 'N' });
    expect(code('O82')[0]).toMatchObject({ assigned: true, supported: true, line: 2 }); // Epic only: agrees
    expect(code('10D00Z1')).toHaveLength(1); // listed twice by the comparison, and in Epic: one row
    expect(code('10D00Z1')[0]).toMatchObject({ family: 'icd10pcs', role: 'procedure', label: 'Low cervical cesarean', assigned: true, supported: true, date: '2026-12-02' });
    // The comparison says not billed, but Epic's charge carries it: billed, once, on the charge's claim.
    expect(code('59514', 'professional')[0]).toMatchObject({ claim_id: 'C5-837P-01', family: 'cpt', role: 'procedure', units: 1, assigned: true, label: 'Cesarean delivery only' });
    expect(code('O14.13', 'professional')[0]).toMatchObject({ role: 'principal' });
    // Every line: its id, its claim, and why the record supports it, with the evidence and the rule.
    expect(code('O14.13')[0]).toMatchObject({
      code_row_id: 'k-9100000005-hospital-O14.13', on_claim: true, claim_id: 'C5-837I-01', claim_ids: ['C5-837I-01'],
      claim_ref: 'Diagnosis 1 (principal)', can_add: null, change_kind: null,
    });
    expect(code('O14.13')[0]).toMatchObject({
      support_summary: 'The admission H&P documents severe preeclampsia.', support_found_by: { path: 'ai_reader+rules' },
    });
    expect(code('O14.13')[0].citations!.map((c) => [c.kind, c.result_id ?? c.note_id ?? c.rule_id])).toEqual([
      ['note', '910000001'], ['lab', '910000010-1'], ['guideline', 'GL-I.C.15'],
    ]);
    expect(code('O14.13')[0].citations![0]).toMatchObject({ quote: 'blood loss 1,400 mL', start: 13, end: 32, library_url: null });
    expect(code('O14.13')[0].citations![2]).toMatchObject({ library_url: 'http://127.0.0.1:8774/#/library?rule=GL-I.C.15' });
    expect(code('O72.1')[0]).toMatchObject({
      on_claim: false, can_add: false, can_add_reason: 'Waits for the answer to the query', blocked_by: null,
      support_summary: null, support_found_by: null, citations: [], kind: 'dx', source_ref: 'finding:c5-f01',
      // Two issues on one line, in order; the line's change is the first that changes the claim.
      finding_id: 'c5-f01', finding_ids: ['c5-f01', 'c5-f02'], change_kinds: ['none', 'add'], change_kind: 'add',
      line: 3, seq_supported: 2,
    });
    expect(code('D62')).toEqual([
      expect.objectContaining({
        code_row_id: 'k-9100000005-hospital-D62', assigned: false, supported: false, on_claim: false, claim_id: null, can_add: false,
        blocked_by: 'c5-f01', change_kind: null, change_kinds: [],
      }),
    ]);
    expect(code('10D00Z1')[0]).toMatchObject({ kind: 'px', finding_ids: [], change_kinds: [], anesthesia_minutes: null });
    expect(code('01967', 'professional')).toEqual([
      expect.objectContaining({
        claim_id: 'C5-837P-02', kind: 'service', anesthesia_minutes: 565, place_of_service: '21', dx_row_ids: ['k-9100000005-professional-O1413'],
      }),
    ]);
    expect(code('O14.13', 'professional').find((x) => x.code_row_id)).toMatchObject({ service_row_ids: ['k-9100000005-professional-01967-T9'] });
    expect(code('0722')).toEqual([
      expect.objectContaining({
        kind: 'revenue', family: 'revenue', revenue_code: '0722', assigned: true, supported: true, support_summary: null, citations: [],
        claim_ref: 'Line 5', line_note: 'Delivery room on 12/02',
      }),
    ]);
    // A diagnosis only Epic's charge points to takes the code's title from the comparison, not the EDG record's name.
    expect(code('O14.13', 'professional').filter((x) => x.csn === '9100000008').map((x) => [x.code_row_id, x.label])).toEqual([
      [null, 'Severe preeclampsia'],
    ]);
    expect(coding.findings.find((f) => f.finding_id === 'c5-f01')).toMatchObject({
      change_kind: 'add', note_says: 'Blood loss 1,400 mL; no anemia named', notes_searched: ['910000002'],
    });
    expect(coding.findings.find((f) => f.finding_id === 'c5-f02')).toMatchObject({ note_says: null, notes_searched: null });
    // A professional diagnosis on two claims is one line, its claim_id as the export lists them; the charges on either
    // claim match it.
    const pdx = code('O14.13', 'professional');
    expect(pdx.filter((x) => x.csn === '9100000005')).toEqual([
      expect.objectContaining({
        code_row_id: 'k-9100000005-professional-O1413', claim_id: 'C5-837P-01,C5-837P-02', claim_ids: ['C5-837P-01', 'C5-837P-02'],
        claim_ref: 'Lines 1 and 2', kind: 'dx', source_ref: 'pro_charge:910000071#dx1',
      }),
    ]);
    // The office visit's lines aren't on a claim yet: they say why, instead of "on the claim".
    expect(code('99213', 'professional')[0]).toMatchObject({ claim_id: null, assigned: true, claim_state: 'Pending signature' });
    expect(code('59514', 'professional')[0].claim_state).toBeNull();

    const f = coding.findings.find((x) => x.finding_id === 'c5-f01')!;
    expect(f).toMatchObject({ critical: true, is_open: true, payment_delta: 1450, deadline: '2026-12-18', status_label: 'Open' });
    expect(f.critical_reasons).toEqual(['Changes payment', 'Moves a quality measure or public report']);
    expect(f.supported).toEqual([{ code: 'O72.1', label: 'Bleeding after delivery', poa: 'N' }]);
    expect(f.citations.map((c) => c.kind)).toEqual(['guideline', 'note', 'lab', 'med']);
    expect(f.citations[0]).toMatchObject({ rule_id: 'GL-ADDITIONAL-DIAGNOSES', rule_version: 'FY2027' });
    expect(f.found_by).toMatchObject({ path: 'ai_reader+rules', model: 'reader-1', prompt_version: 'p3', text: 'The AI reader quoted the note.' });
    expect(f.ccc_url).toBe('http://127.0.0.1:8774/#/worklist?f=c5-f01');
    expect(f.account_label).toBe('Hospital account 7300000005');
    expect(coding.encounters.find((e) => e.csn === '9100000008')).toMatchObject({
      har: null, account_label: 'Billed by the physician group on a professional claim; no hospital account',
    });
    expect(coding.counts).toEqual({ open: 1, critical: 1 });

    const note = coding.notes.find((x) => x.note_id === '910000001')!;
    expect(note.text).toBe('Quantitative blood loss 1,400 mL.');
    expect(note.text.slice(f.citations[1].start!, f.citations[1].end!)).toBe(f.citations[1].quote);
    expect(note).toMatchObject({ document_id: 'NOTE-910000001', author: 'Adaeze Okafor', csn: '9100000005', signed: '2026-12-03T09:30:00' });
    expect(code('O14.13')[0]).toMatchObject({ poa: 'Y' });
    expect(coding.transcripts[0].turns.map((t) => t.turn)).toEqual([1, 2]);
    expect(coding.transcripts[0]).toMatchObject({ title: 'Prenatal visit, 28 weeks', start: '2026-11-10T09:01:00', csn: '9100000008' });
    expect(coding.labs[0]).toMatchObject({ result_id: '910000010-1', name: 'Hemoglobin', value: 7.1, flag: 'Low', ref_range: '12–16' });
    expect(coding.vitals[0]).toMatchObject({ result_id: 'F5-1', name: 'Blood pressure', value: '168/112', unit: 'mmHg' });
    // An administration whose medicine has no master row still shows, named by its order.
    expect(coding.meds.map((m) => [m.result_id, m.action, m.name])).toEqual([
      ['910000023', 'Ordered', 'Nifedipine 30 mg er tab'],
      ['910000020-1', 'Given', 'Magnesium sulfate 4 g IV'],
      ['910000022-1', 'Given', 'Packed red blood cells'],
      ['910000021', 'Ordered', 'Nifedipine 30 mg er tab'],
    ]);
    expect(coding.orders[0]).toMatchObject({ result_id: '910000030', code: '59514' });
    expect(coding.actions[0]).toMatchObject({ action_id: 'c5-a01', finding_ids: ['c5-f01'], kind_label: 'Coding work queue item', state_label: 'Waiting for approval' });
    expect(coding.actions[0].second_review).toEqual({
      required: true, reason: 'The correction raises expected payment by $1,450.00.', role: 'Coding supervisor',
      first_approval: { by: 'R. Ito', ts: '2026-12-15T09:10:00', via: 'worklist', claim_id: 'C5-837I-01' }, done: false, label: 'Needs second review',
    });

    // The coding-director review's fields.
    expect(coding.actions[0]).toMatchObject({ simulated: true, due_label: 'Due 18 Dec', due_days_left: 3, epic_step: 'Assign the codes in the coding work queue', depends_on: ['c5-a00'] });
    expect(coding.actions[0].query).toEqual({
      title: 'Anemia', question: 'Which anemia?', options: ['Acute blood loss anemia', 'Other'], to: 'Dr. Okafor', text: 'To: Dr. Okafor',
      indicators: [{ text: 'Hemoglobin 7.1', source: 'Lab' }],
    });
    expect(f).toMatchObject({ urgency: 'The claim is set to go out tonight', value_coded: 'G1P1', value_supported: 'G1P0', review: null,
      urgency_label: 'Goes out tonight', is_inpatient: true, recovery: -1160, recovery_note: 'The plan pays 80% of the allowed amount.' });
    expect(hospital.payment).toMatchObject({ recovery: -1160, recovery_note: 'The plan pays 80% of the allowed amount.' });
    expect(coding.findings.find((x) => x.finding_id === 'c5-f02')!.review).toEqual({ if_high: '99285', if_moderate: '99284' });
    expect(hospital.drg).toMatchObject({ provisional: true, note: 'Waiting for the anemia query', what_if: [{ label: 'If anemia is documented', drg: '787', price: 12397.2 }] });
    expect(code('O72.1')[0]).toMatchObject({ drg_role: 'cc', drg_role_note: 'A CC for the cesarean DRG' });
    expect(coding.encounters.find((e) => e.csn === '9100000008')).toMatchObject({ setting: 'outpatient' });
    // A service billed on two days is two lines; the comparison's line without a charge keeps its own date and pointers.
    const cesarean = code('59514', 'professional');
    expect(cesarean.map((x) => [x.date, x.line_status])).toEqual([['2026-12-02', null], ['2026-12-03', 'flagged']]);
    expect(cesarean[1]).toMatchObject({ dx: ['O14.13'], modifiers: '22', line_note: 'Flagged for review: a second cesarean line on the next day' });
    expect(cesarean[0].dx).toEqual(['O14.13']);
  });

  it('show the newborn its own stay, linked to the mother\'s pregnancy', async () => {
    const { assembleCoding } = await import('../../rayfin/functions/src/record');
    const coding = assembleCoding(await bundle('Z1009002'), 'Z1009002', [])!;
    const [ep] = coding.episodes;
    expect(ep).toMatchObject({ episode_id: '91000005', pat_id: 'Z1009002', kind: 'newborn', title: 'Newborn stay', csns: ['9100000006'] });
    expect(ep).toMatchObject({ clinical_status: 'Resolved', end: '2026-12-05' });
    // Her mother's planned visit stays on her mother's record.
    expect(coding.episodes.map((e) => e.next_visit ?? null)).toEqual(coding.episodes.map(() => null));
    expect(ep.linked).toEqual({ pat_id: 'Z1009001', relation: 'mother', name: 'Alyssa Moretz', episode_id: '91000004', csns: ['9100000008', '9100000005'] });
    expect(coding.findings.map((f) => f.finding_id)).toEqual(['c5-f03']);
    expect(coding.findings[0].critical_reasons).toEqual(['Filing deadline within 7 days']);
    expect(coding.findings[0].topic).toBe('Birth certificate: maternal transfusion');
    // The mother's transfusion, cited on the newborn's finding, comes with it, marked as hers.
    expect(coding.meds).toEqual([expect.objectContaining({ result_id: '910000022-1', pat_id: 'Z1009001', name: 'Packed red blood cells' })]);
    expect(coding.counts).toEqual({ open: 1, critical: 1 });
  });

  it('give no coding story to a patient without one', async () => {
    const { assembleCoding } = await import('../../rayfin/functions/src/record');
    expect(assembleCoding(await bundle('Z1000001'), 'Z1000001', [])).toBeNull();
  });

  it('keeps patient search and record queries independent of uninstalled coding tables', () => {
    for (const d of ['tsql', 'duckdb'] as const) {
      const { list } = searchSql(d, N, { demo: true }, false);
      expect(list).not.toContain('p360_coding_');
      expect(epicQueries(d, N, false).some((q) => q.id.startsWith('coding'))).toBe(false);
    }
  });

  it('counts open and critical findings in both dialects', () => {
    for (const d of ['tsql', 'duckdb'] as const) {
      const { list } = searchSql(d, N, { demo: true });
      expect(list).toContain('AS code_mismatches');
      expect(list).toContain('AND CAST(f.critical AS INT) = 1) AS critical_mismatches');
    }
    expect(codingQueries('tsql', N).find((q) => q.id === 'codingNotes')!.sql).toContain('p360_time_hno_info');
  });
});

describe('patient record', () => {
  it('counts only encounters that took place as the last contact, and marks a scheduled one planned', async () => {
    const { assembleEpic } = await import('../../rayfin/functions/src/record');
    const empty = ['conditions', 'documents', 'labs', 'medications', 'nodules', 'procedures', 'series', 'studies', 'viewer', 'visitDiagnoses', 'vitals'];
    const rows: Record<string, Row[]> = Object.fromEntries(empty.map((k) => [k, []]));
    rows.patient = [{ patient_id: 'Z1', birth_date: '1999-03-01' }];
    rows.index = [];
    rows.encounters = [
      { encounter_id: '1', start: '2026-12-08T18:00:00', stop: '2026-12-12T11:00:00', encounter_type: 'Hospital Encounter', patient_class: 'Inpatient', appt_status: 2 },
      { encounter_id: '2', start: '2027-01-20T09:30:00', stop: null, encounter_type: 'Office Visit', patient_class: null, appt_status: 1 },
    ];
    const b = assembleEpic(rows, {} as never, {} as never);
    expect(b.patient.last_contact_date).toBe('2026-12-08');
    expect(b.encounters.map((e) => [e.encounter_id, e.planned])).toEqual([
      ['1', false],
      ['2', true],
    ]);
    // The Encounters tab lists the planned visit, marked planned, and opens on the last visit that took place.
    const { buildModel } = await import('../components/patient/Timeline');
    const { defaultItem, itemsFor } = await import('../lib/record');
    const visits = itemsFor('visits', buildModel(b).marks, new Set());
    expect(visits.map((m) => [m.id, !!m.planned])).toEqual([
      ['v:1', false],
      ['v:2', true],
    ]);
    expect(defaultItem(visits)?.id).toBe('v:1');
  });
});
