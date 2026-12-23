-- Organization (owner F1c): the health system's hospitals, payers, payer base rates and providers (SPEC 3.2).
-- Loaded from data/profiles/<system>.json by build/ref_profile.py; another system's profile replaces these rows.

CREATE TABLE IF NOT EXISTS hospital (
    hospital_id VARCHAR,          -- lakeshore, pinecrest, ...
    ccn         VARCHAR,          -- CMS certification number (a campus carries its parent's)
    name        VARCHAR,
    short       VARCHAR,
    city        VARCHAR,
    state       VARCHAR,
    lat         DOUBLE,
    lon         DOUBLE,
    beds        INTEGER,
    has_ld      BOOLEAN,          -- labor and delivery
    nicu_level  VARCHAR,          -- 'II', 'III', 'IV' or NULL
    trauma      VARCHAR,          -- state trauma designation level or NULL
    region      VARCHAR,
    public      JSON,             -- public figures, each with value, source, url and date
    system_id   VARCHAR,
    emergency   BOOLEAN,
    campus_of   VARCHAR,          -- hospital_id of the licensed parent for a campus without its own CCN
    address     VARCHAR,
    zip         VARCHAR,
    joined_on   DATE,             -- when the hospital joined the system, for recent additions
    services    JSON
);

CREATE TABLE IF NOT EXISTS payer (
    payer_id  VARCHAR,
    name      VARCHAR,
    kind      VARCHAR,            -- medicare, medicare_advantage, medicaid_ffs, medicaid_plan, commercial, self_pay
    state     VARCHAR,            -- NC, SC or NULL for national
    grouper   VARCHAR,            -- msdrg_v44, msdrg_v44_nc, aprdrg_v42_placeholder, contract
    pricing   JSON,               -- how ccc.drg.pricing prices this payer's claims
    system_id VARCHAR,
    short     VARCHAR,
    parent    VARCHAR             -- the plan's parent company, where it helps grouping
);

CREATE TABLE IF NOT EXISTS payer_base_rate (
    payer_id    VARCHAR,
    hospital_id VARCHAR,
    version_id  VARCHAR,          -- the pricing version the base comes from (ipps-fy2027-cn, nc-medicaid-base-2026-07)
    base_rate   DOUBLE,           -- dollars per relative weight of 1.0
    basis       VARCHAR,          -- medicare_ipps, nc_medicaid, contract_pct_medicare, illustrative
    note        VARCHAR
);

CREATE TABLE IF NOT EXISTS provider (
    prov_id     VARCHAR,
    name        VARCHAR,          -- synthetic
    specialty   VARCHAR,
    hospital_id VARCHAR,
    "group"     VARCHAR,          -- medical_group, independent
    credential  VARCHAR,          -- MD, DO, CNM, CRNA, NP, PA
    role        VARCHAR           -- hospitalist, laborist, ... (the specialty's working role)
);
