-- Encounters, accounts, claims (SPEC 3.3), ob_episode (SPEC 3.4), findings and repricing (SPEC 3.5).
-- Owner of this file: P0 (the hospital-wide population). The columns are exactly the SPEC's, with the same types as
-- build/build_cases.py's FALLBACK_DDL, so the reference cases (F3), the engines (E1, E2) and the population share
-- one shape. CREATE TABLE IF NOT EXISTS: a module that sorts earlier and defines the same table wins.

CREATE TABLE IF NOT EXISTS patient (
    pat_id      VARCHAR,
    mrn         VARCHAR,
    name        VARCHAR,
    sex         VARCHAR,
    birth_date  DATE,
    zip         VARCHAR,
    payer_id    VARCHAR
);

CREATE TABLE IF NOT EXISTS encounter (
    csn             VARCHAR,
    pat_id          VARCHAR,
    hospital_id     VARCHAR,
    setting         VARCHAR,   -- inpatient, observation, emergency, outpatient_surgery, clinic, obstetric_inpatient, newborn
    template        VARCHAR,
    service_line    VARCHAR,
    admit_ts        TIMESTAMP,
    discharge_ts    TIMESTAMP,
    attending_id    VARCHAR,
    payer_id        VARCHAR,
    hsp_account_id  VARCHAR,
    mother_csn      VARCHAR,
    episode_id      VARCHAR,
    chart_level     BOOLEAN,
    case_id         VARCHAR,
    status          VARCHAR    -- open, discharged, billed, paid, denied
);

CREATE TABLE IF NOT EXISTS hsp_account (
    hsp_account_id  VARCHAR,
    pat_id          VARCHAR,
    hospital_id     VARCHAR,
    payer_id        VARCHAR,
    account_class   VARCHAR,   -- inpatient, outpatient
    admit_date      DATE,
    discharge_date  DATE,
    total_charges   DOUBLE
);

CREATE TABLE IF NOT EXISTS account_dx (
    hsp_account_id  VARCHAR,
    line            INTEGER,   -- 1 = principal
    code            VARCHAR,
    poa             VARCHAR,   -- Y, N, U, W, 1 or NULL
    version_id      VARCHAR,
    source          VARCHAR    -- final
);

CREATE TABLE IF NOT EXISTS account_px (
    hsp_account_id  VARCHAR,
    line            INTEGER,
    code            VARCHAR,
    px_date         DATE,
    version_id      VARCHAR
);

CREATE TABLE IF NOT EXISTS account_drg (
    hsp_account_id   VARCHAR,
    kind             VARCHAR,  -- billed, payer, recomputed
    grouper_version  VARCHAR,
    drg              VARCHAR,
    mdc              VARCHAR,
    weight           DOUBLE,
    price            DOUBLE,
    payer_id         VARCHAR,
    computed_ts      TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pro_charge (
    charge_id      VARCHAR,
    csn            VARCHAR,
    prov_id        VARCHAR,
    dos            DATE,
    code           VARCHAR,
    modifiers      JSON,
    units          INTEGER,
    dx             JSON,
    billed_amount  DOUBLE,
    status         VARCHAR
);

CREATE TABLE IF NOT EXISTS claim (
    claim_id           VARCHAR,
    kind               VARCHAR,  -- 837I, 837P
    hsp_account_id     VARCHAR,
    charge_ids         JSON,
    payer_id           VARCHAR,
    frequency          VARCHAR,  -- 1, 7, 8
    original_claim_id  VARCHAR,
    billed             DOUBLE,
    submitted_ts       TIMESTAMP,
    status             VARCHAR,
    payer_claim_number VARCHAR   -- the payer's claim control number on its 835 (CLP07), once adjudicated
);
ALTER TABLE claim ADD COLUMN IF NOT EXISTS payer_claim_number VARCHAR;

CREATE TABLE IF NOT EXISTS remit (
    claim_id         VARCHAR,
    ts               TIMESTAMP,
    paid             DOUBLE,
    carc             JSON,
    rarc             JSON,
    denial_category  VARCHAR,
    payer_drg        VARCHAR
);

CREATE TABLE IF NOT EXISTS cdi_query (
    query_id        VARCHAR,
    hsp_account_id  VARCHAR,
    csn             VARCHAR,
    prov_id         VARCHAR,
    condition       VARCHAR,
    question        VARCHAR,
    options         JSON,
    indicators      JSON,
    status          VARCHAR,
    sent_ts         TIMESTAMP,
    answered_ts     TIMESTAMP,
    answer          VARCHAR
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

CREATE TABLE IF NOT EXISTS reprice (
    hsp_account_id  VARCHAR,
    scenario        VARCHAR,   -- as_billed, with_findings, as_of:<date>, version:<version_id>
    drg             VARCHAR,
    weight          DOUBLE,
    price           DOUBLE,
    versions        JSON,
    computed_ts     TIMESTAMP
);

-- The population's own bookkeeping (P0): the volumes it was scaled to and the rates it realized, each with its source.
CREATE TABLE IF NOT EXISTS pop_volume (
    hospital_id   VARCHAR,
    setting       VARCHAR,   -- inpatient (all discharges), births, observation, emergency, outpatient_surgery, clinic, open_stays
    annual        DOUBLE,    -- the stated annual volume
    window_target INTEGER,   -- the count the window should hold (annual x 440/365, or the census for open stays)
    generated     INTEGER,
    basis         JSON       -- how the figure was reached, with sources
);

CREATE TABLE IF NOT EXISTS pop_rate (
    rate_id     VARCHAR,
    module      VARCHAR,
    type        VARCHAR,
    label       VARCHAR,
    target      DOUBLE,
    realized    DOUBLE,
    tolerance   DOUBLE,
    numerator   DOUBLE,
    denominator DOUBLE,
    unit        VARCHAR,     -- share, dollar_share
    basis       VARCHAR,     -- published, derived, calibrated, assumption
    source      JSON
);

-- Expected payment per population encounter as billed: the dollar base of the gap river (facility from the DRG price
-- or, for outpatient facility claims, an illustrative share of charges; professional from the fee schedule).
CREATE TABLE IF NOT EXISTS pop_value (
    csn           VARCHAR,
    facility      DOUBLE,
    professional  DOUBLE,
    expected      DOUBLE
);

CREATE TABLE IF NOT EXISTS pop_meta (
    key    VARCHAR,
    value  JSON
);

-- The payer-audit lens: Medicare audit rates (CERT 2026, OIG) applied to this system's Medicare claims as the dollars
-- a review would put at risk, by module, rate, hospital and month (population_exposure.py). Never drawn as findings.
CREATE TABLE IF NOT EXISTS pop_exposure (
    module       VARCHAR,
    rate_id      VARCHAR,
    hospital_id  VARCHAR,
    month        DATE,
    claims       INTEGER,
    amount       DOUBLE,
    label        VARCHAR,
    lens         VARCHAR,
    source       JSON
);
