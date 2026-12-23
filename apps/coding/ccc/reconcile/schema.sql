-- Findings, repricing and stored engine results (SPEC 3.5). Owner: E1 (P0 writes population findings to the same
-- tables). The SPEC's columns come first, with the types of ccc/synth/schema.sql; the extras after them are nullable,
-- so writers that don't know them keep working.

CREATE TABLE IF NOT EXISTS finding (
    finding_id      VARCHAR,
    csn             VARCHAR,
    hsp_account_id  VARCHAR,
    module          VARCHAR,
    type            VARCHAR,
    record          VARCHAR,
    code_from       VARCHAR,
    code_to         VARCHAR,
    poa_from        VARCHAR,
    poa_to          VARCHAR,
    summary         VARCHAR,
    evidence        JSON,
    rule_versions   JSON,
    paths           JSON,
    confidence      VARCHAR,   -- high, medium, low
    direction       VARCHAR,   -- up, down, neutral
    dollars_delta   DOUBLE,
    quality         JSON,
    status          VARCHAR,   -- open, in_progress, resolved, dismissed
    created_ts      TIMESTAMP
);
-- Money at risk under a scenario that hasn't happened (a payer's clinical validation), never mixed into dollars_delta.
ALTER TABLE finding ADD COLUMN IF NOT EXISTS dollars_at_risk DOUBLE;
ALTER TABLE finding ADD COLUMN IF NOT EXISTS scenario VARCHAR;
-- When the evidence behind the finding became sufficient (the encounter replay places it there).
ALTER TABLE finding ADD COLUMN IF NOT EXISTS appears_ts TIMESTAMP;
-- The rest of the SPEC 5.2 finding shape: rule, cc_mcc, change, pricing, due, dollars_note, claim_id ...
ALTER TABLE finding ADD COLUMN IF NOT EXISTS detail JSON;
ALTER TABLE finding ADD COLUMN IF NOT EXISTS snapshot_id VARCHAR;
ALTER TABLE finding ADD COLUMN IF NOT EXISTS source VARCHAR;     -- engines (E1), population (P0)

CREATE TABLE IF NOT EXISTS reprice (
    hsp_account_id  VARCHAR,
    scenario        VARCHAR,   -- as_billed, with_findings, as_of:<date>, version:<version_id>, if_denied:<rule_id>,
                               -- if_denied_with_findings:<rule_id>
    drg             VARCHAR,
    weight          DOUBLE,
    price           DOUBLE,
    versions        JSON,
    computed_ts     TIMESTAMP
);
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS csn VARCHAR;
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS claim_id VARCHAR;   -- professional claims (no hospital account)
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS record VARCHAR;     -- facility_claim, pro_claim
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS payer_id VARCHAR;
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS method VARCHAR;
ALTER TABLE reprice ADD COLUMN IF NOT EXISTS detail JSON;

-- The engines' full answer for an encounter in the SPEC 5.2 shape, as computed by build/build_findings.py, so
-- GET /api/encounter/{csn} serves it without recomputing. One row per csn and run mode.
CREATE TABLE IF NOT EXISTS engine_result (
    csn          VARCHAR,
    mode         VARCHAR,      -- reproduce
    as_of        TIMESTAMP,
    computed_ts  TIMESTAMP,
    snapshot_id  VARCHAR,
    fingerprint  VARCHAR,      -- sha256 of the evidence the run read
    versions     JSON,
    payload      JSON
);
