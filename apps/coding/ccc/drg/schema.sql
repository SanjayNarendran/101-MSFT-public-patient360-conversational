-- MS-DRG tables, CC/MCC lists and pricing reference (owner F1c). Codes without dots; DRGs as 3-character strings.
-- Every row carries the version_id of the publication it came from; that version's clocks live in `version`.

-- Table 5: one row per MS-DRG per weights publication (final rule, correction notice).
CREATE TABLE IF NOT EXISTS ref_drg (
    version_id      VARCHAR,   -- CMS-1849-CN, CMS-1849-FR, CMS-1833-FR, CMS-1808-CN, ...
    drg             VARCHAR,   -- '807'
    mdc             VARCHAR,   -- '14', 'PRE', or NULL (981-989, 998, 999)
    type            VARCHAR,   -- MED, SURG
    title           VARCHAR,
    weight          DOUBLE,    -- relative weight before the 10 percent cap
    weight_capped   DOUBLE,    -- with the cap on year-over-year decreases applied: the weight Medicare pays
    gmlos           DOUBLE,
    amlos           DOUBLE,
    post_acute      BOOLEAN,
    special_pay     BOOLEAN,
    grouper_version VARCHAR,   -- msdrg-v44
    fiscal_year     VARCHAR    -- FY2027
);

-- Tables 6I and 6J (and 6K part 1): each diagnosis code that is a CC or MCC as a secondary diagnosis.
CREATE TABLE IF NOT EXISTS ref_ccmcc (
    version_id  VARCHAR,       -- ccmcc-v44
    code        VARCHAR,
    level       VARCHAR,       -- MCC, CC
    label       VARCHAR,       -- CMS's ICD-10-CM description as printed in the table
    alive_only  BOOLEAN,       -- 6K part 2: a CC or MCC only when the patient is discharged alive
    hac         VARCHAR        -- HAC category from 6K part 1 ('05'), NULL if none
);

-- Table 6K part 1: the PDX collection that excludes each CC/MCC (the code is a non-CC when the principal diagnosis
-- is in the collection); members are in ref_cc_exclusion_pdx.
CREATE TABLE IF NOT EXISTS ref_cc_exclusion (
    version_id  VARCHAR,
    code        VARCHAR,       -- the secondary diagnosis
    collection  VARCHAR,       -- '0509'; NULL when the code has no exclusions ('No Excl')
    pdx_count   INTEGER
);

CREATE TABLE IF NOT EXISTS ref_cc_exclusion_pdx (
    version_id  VARCHAR,
    collection  VARCHAR,
    pdx         VARCHAR
);

-- Table 6K part 3: secondary diagnoses that don't count as CC/MCC in the named MS-DRGs.
CREATE TABLE IF NOT EXISTS ref_cc_drg_exclusion (
    version_id  VARCHAR,
    mdc         VARCHAR,
    drgs        VARCHAR,       -- '082-084'
    title       VARCHAR,
    code        VARCHAR
);

-- IPPS Tables 1A-1E: national standardized amounts (operating labor/nonlabor by wage index band and update) and the
-- capital federal rate.
CREATE TABLE IF NOT EXISTS ref_ipps_rate (
    version_id   VARCHAR,      -- CMS-1849-CN (rates) ...
    fiscal_year  VARCHAR,
    component    VARCHAR,      -- operating, capital
    wage_band    VARCHAR,      -- gt1 (wage index above 1), le1, all
    update_case  VARCHAR,      -- full (quality data and EHR), no_ehr, no_quality, neither
    labor        DOUBLE,
    nonlabor     DOUBLE,
    labor_share  DOUBLE,
    rate         DOUBLE        -- labor + nonlabor, or the capital rate
);

-- IPPS Table 2: case-mix index and wage index by CCN.
CREATE TABLE IF NOT EXISTS ref_wage_index (
    version_id     VARCHAR,
    fiscal_year    VARCHAR,
    ccn            VARCHAR,
    wage_index     DOUBLE,     -- with the cap and the low-wage-index transition where listed
    out_migration  DOUBLE,     -- added to the wage index where listed
    cmi            DOUBLE,     -- Medicare case-mix index of the table's base year
    cmi_year       VARCHAR,
    geo_cbsa       VARCHAR,
    payment_cbsa   VARCHAR,
    county         VARCHAR
);

-- NC Medicaid: MS-DRG weights (NC's own) and hospital base rates.
CREATE TABLE IF NOT EXISTS ref_nc_drg_weight (
    version_id   VARCHAR,      -- nc-medicaid-drg-v44
    drg          VARCHAR,      -- MS-DRG ('807') or NC's LARC DRGs ('1774')
    title        VARCHAR,
    weight       DOUBLE,
    alos         DOUBLE,
    cost_outlier DOUBLE,
    day_outlier  DOUBLE,
    effective_on DATE
);

CREATE TABLE IF NOT EXISTS ref_nc_base_rate (
    version_id   VARCHAR,      -- nc-medicaid-base-2026-07
    medicaid_id  VARCHAR,
    ccn          VARCHAR,
    npi          VARCHAR,
    org_name     VARCHAR,
    dba_name     VARCHAR,
    base_rate    DOUBLE,
    prior_rate   DOUBLE,
    effective_on DATE,
    end_on       DATE,
    note         VARCHAR
);

-- Physician fee schedule: RVUs for the app's codes (numbers only; no CPT descriptors), NC GPCIs and conversion factors.
CREATE TABLE IF NOT EXISTS ref_pfs_rvu (
    version_id    VARCHAR,     -- pfs-cy2025, pfs-cy2026, pfs-cy2027
    code          VARCHAR,
    modifier      VARCHAR,     -- '' for the global service, 26, TC, 53 ...
    status        VARCHAR,
    work_rvu      DOUBLE,
    pe_nonfac     DOUBLE,
    pe_fac        DOUBLE,
    mp_rvu        DOUBLE,
    global_days   VARCHAR,
    conv_factor   DOUBLE       -- as printed in the file
);

CREATE TABLE IF NOT EXISTS ref_pfs_gpci (
    version_id  VARCHAR,
    mac         VARCHAR,
    state       VARCHAR,
    locality    VARCHAR,
    name        VARCHAR,
    work_gpci   DOUBLE,        -- with the 1.0 work floor where the file applies it
    pe_gpci     DOUBLE,
    mp_gpci     DOUBLE
);

CREATE TABLE IF NOT EXISTS ref_pfs_cf (
    version_id  VARCHAR,
    kind        VARCHAR,       -- physician, physician_apm, anesthesia, anesthesia_apm
    cf          DOUBLE,
    source_url  VARCHAR,
    note        VARCHAR
);

-- Hospital outpatient PPS (versions opps-cy2025 to opps-cy2027): every APC from Addendum A, and the status indicator and
-- APC of the codes the app uses from Addendum B (numbers only; no CPT descriptors). Rates are national and unadjusted.
CREATE TABLE IF NOT EXISTS ref_opps_apc (
    version_id  VARCHAR,
    apc         VARCHAR,
    title       VARCHAR,       -- CMS's APC group title
    si          VARCHAR,       -- status indicator
    weight      DOUBLE,        -- relative weight (NULL for drugs and other APCs paid without one)
    rate        DOUBLE,        -- national unadjusted payment rate, dollars
    copay       DOUBLE,        -- national unadjusted copayment
    min_copay   DOUBLE
);

CREATE TABLE IF NOT EXISTS ref_opps_hcpcs (
    version_id  VARCHAR,
    code        VARCHAR,
    si          VARCHAR,
    apc         VARCHAR,       -- NULL when the code has no APC (packaged, not paid under the OPPS, ...)
    weight      DOUBLE,
    rate        DOUBLE,
    copay       DOUBLE
);

CREATE TABLE IF NOT EXISTS ref_opps_cf (
    version_id   VARCHAR,
    cf           DOUBLE,       -- the conversion factor the final rule states (rate = relative weight x cf)
    labor_share  DOUBLE,       -- share of the APC payment adjusted by the hospital's wage index (0.60)
    wage_fy      VARCHAR,      -- the IPPS fiscal year whose wage index the OPPS year uses
    source_url   VARCHAR,
    note         VARCHAR
);

-- Hospitals CMS lists in Addendum R as subject to the 340B remedy offset, with the ratio Addendum B prints for their
-- payments under the listed status indicators (0.9951 in CY2026, 0.9804 in CY2027).
CREATE TABLE IF NOT EXISTS ref_opps_remedy (
    version_id  VARCHAR,
    ccn         VARCHAR,
    name        VARCHAR,
    state       VARCHAR,
    ratio       DOUBLE,
    si_list     VARCHAR        -- comma-separated status indicators the ratio applies to
);
