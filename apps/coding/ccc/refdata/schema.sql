-- Code sets (owner F1a). Codes are stored without dots. Every row carries the version_id of the release it came
-- from; the release's dates (both clocks) live in `version` (owner F1b, ccc/rules/schema.sql).

CREATE TABLE IF NOT EXISTS ref_code (
    family       VARCHAR,   -- icd10cm, icd10pcs, cpt, hcpcs
    code         VARCHAR,
    version_id   VARCHAR,
    short_label  VARCHAR,
    long_label   VARCHAR,   -- NULL for CPT (licensed descriptors are never stored)
    billable     BOOLEAN,   -- ICD-10: valid for submission (not a header); HCPCS: a procedure code, not a modifier
    chapter      VARCHAR,   -- ICD-10-CM chapter number, ICD-10-PCS section character, CPT section, HCPCS letter
    extra        JSON
);

-- Changes listed in each ICD-10 release's order addenda (Add, Delete, Revise from, Revise to).
CREATE TABLE IF NOT EXISTS ref_code_change (
    family       VARCHAR,
    version_id   VARCHAR,
    seq          INTEGER,
    action       VARCHAR,   -- add, delete, revise_from, revise_to
    code         VARCHAR,
    billable     BOOLEAN,
    short_label  VARCHAR,
    long_label   VARCHAR
);

-- The ICD-10-CM Tabular List as a tree: chapters (CH15), sections (O10-O16), categories and codes.
CREATE TABLE IF NOT EXISTS ref_icd10cm_tabular (
    version_id   VARCHAR,
    node         VARCHAR,   -- code without dots, section id or CHnn
    kind         VARCHAR,   -- chapter, section, category, subcategory, code
    parent       VARCHAR,
    depth        INTEGER,
    chapter      VARCHAR,
    section      VARCHAR,
    label        VARCHAR,
    seq          INTEGER
);

-- Tabular conventions. kind: includes, inclusion_term, excludes1, excludes2, code_first, use_additional, code_also,
-- note, seventh_character. target_codes: codes and ranges the note names (prefixes; 'D55-D58' for a range); for
-- seventh_character, the codes that require a 7th character under this definition. extra.chars holds the 7th
-- characters and their meanings.
CREATE TABLE IF NOT EXISTS ref_icd10cm_note (
    version_id   VARCHAR,
    code         VARCHAR,   -- the tabular node the note sits on
    kind         VARCHAR,
    seq          INTEGER,
    text         VARCHAR,
    target_codes JSON,
    extra        JSON
);

-- The Alphabetic Index (source 'index') and the External Cause Index ('eindex'), one row per term in document order.
-- path joins the term titles (without nonessential modifiers) with ' > '.
CREATE TABLE IF NOT EXISTS ref_icd10cm_index (
    version_id   VARCHAR,
    source       VARCHAR,
    seq          INTEGER,
    depth        INTEGER,   -- 0 for a main term
    main_term    VARCHAR,   -- lower-case main term, for filtering
    path         VARCHAR,
    term         VARCHAR,
    nemod        VARCHAR,   -- nonessential modifiers, as printed
    code         VARCHAR,   -- without dots or dash
    code_raw     VARCHAR,   -- as printed, e.g. 'O14.1-'
    needs_more   BOOLEAN,   -- printed with a dash: the Tabular supplies more characters
    manif        VARCHAR,   -- manifestation code printed in brackets
    see          VARCHAR,
    see_also     VARCHAR,
    see_cat      VARCHAR    -- 'see category' or 'see subcategory' target
);

CREATE TABLE IF NOT EXISTS ref_icd10cm_conversion (
    version_id    VARCHAR,
    code          VARCHAR,  -- current code
    effective_on  DATE,
    effective_raw VARCHAR,
    previous_code VARCHAR,
    previous_raw  VARCHAR
);

CREATE TABLE IF NOT EXISTS ref_icd10cm_poa_exempt (
    version_id   VARCHAR,
    code         VARCHAR,
    label        VARCHAR
);

-- CDC severe maternal morbidity: indicators, the code patterns as published, and the patterns expanded against the
-- loaded ICD-10-CM and ICD-10-PCS releases.
CREATE TABLE IF NOT EXISTS ref_smm_indicator (
    version_id          VARCHAR,
    indicator_id        VARCHAR,
    indicator           VARCHAR,
    kind                VARCHAR,   -- dx or pr
    excluded_from_count BOOLEAN,   -- blood transfusion: 'excluded, but could be examined separately'
    icd10_text          VARCHAR,
    icd9_text           VARCHAR,
    seq                 INTEGER
);

CREATE TABLE IF NOT EXISTS ref_smm_pattern (
    version_id    VARCHAR,
    indicator_id  VARCHAR,
    family        VARCHAR,
    pattern       VARCHAR,   -- as published
    code_from     VARCHAR,   -- without dots or x placeholders
    code_to       VARCHAR,   -- range end (inclusive, as a prefix); NULL for a single prefix
    seq           INTEGER
);

CREATE TABLE IF NOT EXISTS ref_smm_code (
    version_id    VARCHAR,
    indicator_id  VARCHAR,
    family        VARCHAR,
    code          VARCHAR
);

-- CMS-HCC mappings by payment year (version), with labels, factors and hierarchies from CMS's model software.
CREATE TABLE IF NOT EXISTS ref_hcc_map (
    version_id   VARCHAR,
    model        VARCHAR,   -- V28, V24, V22, ESRD_V21, ESRD_V24, RXHCC_V08
    code         VARCHAR,
    hcc          VARCHAR,
    payment_year_flag BOOLEAN
);

CREATE TABLE IF NOT EXISTS ref_hcc_label (
    version_id   VARCHAR,
    model        VARCHAR,
    hcc          VARCHAR,
    label        VARCHAR,
    factor_community_nondual_aged DOUBLE,
    factors      JSON
);

CREATE TABLE IF NOT EXISTS ref_hcc_hierarchy (
    version_id   VARCHAR,
    model        VARCHAR,
    hcc          VARCHAR,
    drops        JSON       -- HCCs set aside when this one is present
);

-- AHRQ HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM.
CREATE TABLE IF NOT EXISTS ref_elixhauser_measure (
    version_id   VARCHAR,
    measure      VARCHAR,   -- e.g. HF, RENLFL_MOD
    abbr         VARCHAR,   -- SAS name, e.g. CMR_HF
    label        VARCHAR,
    uses_poa     BOOLEAN
);

CREATE TABLE IF NOT EXISTS ref_elixhauser_map (
    version_id   VARCHAR,
    code         VARCHAR,
    flag         VARCHAR,   -- mapping column, e.g. CBVD_POA
    measure      VARCHAR    -- comorbidity it counts toward, e.g. CBVD
);
