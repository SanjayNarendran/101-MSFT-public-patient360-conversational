-- Clinical evidence (SPEC 3.4) and evidence snapshots (SPEC 3.5). Owner: E1.
-- Types match build/build_cases.py's FALLBACK_DDL and ccc/synth/schema.sql, so the reference cases (F3), the population
-- (P0) and the engines share one shape. Columns past the SPEC's are nullable extras that the case files carry
-- (a note's title, delivery times); loaders that don't know them leave them NULL.
-- Vocabulary beyond SPEC 3.4: lab tests egfr, hba1c, uacr; flowsheet measure mvu; order kinds imaging_result,
-- lab_result, admission, observation, transfusion.

CREATE TABLE IF NOT EXISTS flowsheet (
    csn      VARCHAR,
    ts       TIMESTAMP,
    measure  VARCHAR,   -- sbp, dbp, map, hr, temp_c, rr, spo2, fio2, o2_device, o2_lpm, gcs, cam_icu, rass, weight_kg,
                        -- bmi, urine_ml, qbl_ml, cervix_cm, station, fhr_category, pain, mvu
    value    DOUBLE,
    text     VARCHAR,
    unit     VARCHAR
);

CREATE TABLE IF NOT EXISTS lab (
    csn    VARCHAR,
    ts     TIMESTAMP,
    test   VARCHAR,     -- lactate, wbc, bands, creatinine, bun, platelets, hgb, hct, bilirubin, inr, fibrinogen, albumin,
                        -- prealbumin, bnp, troponin, sodium, potassium, glucose, pao2, paco2, ph, ast, alt, uric_acid,
                        -- protein_creatinine_ratio, bile_acids, gbs, blood_culture, sputum_culture, urine_culture,
                        -- type_screen, egfr, hba1c, uacr
    value  DOUBLE,
    text   VARCHAR,
    unit   VARCHAR,
    flag   VARCHAR
);

CREATE TABLE IF NOT EXISTS mar (
    csn           VARCHAR,
    ts            TIMESTAMP,
    drug          VARCHAR,
    dose          VARCHAR,
    unit          VARCHAR,
    route         VARCHAR,
    order_reason  VARCHAR
);

CREATE TABLE IF NOT EXISTS orders (
    csn     VARCHAR,
    ts      TIMESTAMP,
    kind    VARCHAR,    -- imaging, imaging_result, lab, lab_result, medication, admission, observation, procedure,
                        -- surgery, transfusion, consult, nursing, diet, order_set, request, referral, discharge
    detail  VARCHAR
);

CREATE TABLE IF NOT EXISTS note (
    note_id       VARCHAR,
    csn           VARCHAR,
    author_id     VARCHAR,
    kind          VARCHAR,  -- hp, progress, consult, op, procedure, discharge, ed, clinic, delivery, anesthesia,
                            -- nursing, dietitian, addendum
    service_from  TIMESTAMP,
    signed_ts     TIMESTAMP,
    status        VARCHAR,  -- signed, unsigned, addendum
    text          VARCHAR
);
ALTER TABLE note ADD COLUMN IF NOT EXISTS title VARCHAR;

CREATE TABLE IF NOT EXISTS transcript (
    transcript_id  VARCHAR,
    csn            VARCHAR,
    ts_start       TIMESTAMP,
    ts_end         TIMESTAMP,
    path           VARCHAR,  -- JSON file under data/cases/... or data/generated/transcripts/, relative to apps/coding
    source         VARCHAR,  -- ambient_synthetic, public_cc_by, public_mit
    attribution    VARCHAR
);

CREATE TABLE IF NOT EXISTS problem_list (
    pat_id       VARCHAR,
    code         VARCHAR,
    noted_ts     TIMESTAMP,
    resolved_ts  TIMESTAMP,
    status       VARCHAR
);

CREATE TABLE IF NOT EXISTS ob_episode (
    episode_id        VARCHAR,
    pat_id            VARCHAR,
    start_date        DATE,
    edd               DATE,
    gravida           INTEGER,
    para              INTEGER,
    prior_cesareans   INTEGER,
    status            VARCHAR,   -- open, delivered
    first_visit_date  DATE,
    visits_2026       INTEGER,
    visits_2027       INTEGER
);

CREATE TABLE IF NOT EXISTS ob_delivery (
    csn                 VARCHAR,
    episode_id          VARCHAR,
    baby_csn            VARCHAR,
    delivery_ts         TIMESTAMP,
    labor_start_ts      TIMESTAMP,
    method              VARCHAR,   -- spontaneous_vaginal, operative_vaginal, primary_cesarean, repeat_cesarean, vbac
    presentation        VARCHAR,
    ga_weeks            INTEGER,
    ga_days             INTEGER,
    plurality           INTEGER,
    induction           BOOLEAN,
    augmentation        BOOLEAN,
    episiotomy          BOOLEAN,
    laceration_degree   INTEGER,
    qbl_ml              DOUBLE,
    apgar1              INTEGER,
    apgar5              INTEGER,
    birth_weight_g      INTEGER,
    nicu                BOOLEAN,
    outcome             VARCHAR
);
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS induction_start_ts TIMESTAMP;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS rom_ts TIMESTAMP;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS rom_type VARCHAR;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS epidural_ts TIMESTAMP;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS cesarean_decision_ts TIMESTAMP;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS incision_ts TIMESTAMP;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS indication VARCHAR;
ALTER TABLE ob_delivery ADD COLUMN IF NOT EXISTS trial_of_labor BOOLEAN;

CREATE TABLE IF NOT EXISTS birth_certificate (
    baby_csn   VARCHAR,
    fields     JSON,     -- NCHS facility worksheet items
    filed_ts   TIMESTAMP,
    due_date   DATE,
    status     VARCHAR
);

-- The clinical truth and what the documentation supports, per encounter. Read only by ccc.evaluate and tests.
CREATE TABLE IF NOT EXISTS truth (
    csn     VARCHAR,
    answer  JSON
);

-- One immutable copy of the evidence an engine run read: data/generated/snapshots/<csn>/<sha256>.json.
CREATE TABLE IF NOT EXISTS evidence_snapshot (
    snapshot_id  VARCHAR,
    csn          VARCHAR,
    created_ts   TIMESTAMP,
    sha256       VARCHAR,
    path         VARCHAR    -- relative to apps/coding
);
