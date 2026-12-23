-- Rules registry (owner F1b): versions of every code set and rule with two clocks, plus local approval and deployment.
-- Valid time:    valid_from <= service date < valid_to (NULL valid_to = open-ended).
-- Recorded time: recorded_at <= as_of < superseded_at (NULL superseded_at = still current).
-- Write through ccc.rules (add_version, supersede, mark_approved, mark_deployed, add_rule, add_rule_version) or insert
-- BY NAME; never positional INSERTs, so columns can be added later without breaking writers.

CREATE TABLE IF NOT EXISTS version (
    version_id    VARCHAR PRIMARY KEY,
    family        VARCHAR NOT NULL,   -- icd10cm, icd10pcs, cpt, hcpcs, msdrg, msdrg_weights, ccmcc, mce, ncci, smm, hcc,
                                      -- elixhauser, ecqm, payer_policy, signal_criteria, coding_guideline, query_practice,
                                      -- pricing, profile
    label         VARCHAR,            -- FY2027, v44, CY2027, CMS-1849-CN
    valid_from    DATE,
    valid_to      DATE,               -- exclusive
    published_on  DATE,
    recorded_at   TIMESTAMP,
    superseded_at TIMESTAMP,
    approved_on   DATE,               -- the active profile's local approval (version_deployment holds every system's)
    deployed_on   DATE,               -- the active profile's local deployment
    source_url    VARCHAR,
    source_sha256 VARCHAR,
    notes         VARCHAR
);

-- Which version replaced which, and when (version.superseded_at holds the time on the replaced row as well).
CREATE TABLE IF NOT EXISTS version_supersession (
    version_id    VARCHAR NOT NULL,   -- the version replaced
    by_version_id VARCHAR NOT NULL,   -- the version that replaces it
    superseded_at TIMESTAMP,
    recorded_at   TIMESTAMP,
    PRIMARY KEY (version_id, by_version_id)
);

-- Local approval and deployment, per health system profile. A version with a row here for a system is deployment
-- tracked there: reproduction uses it only from deployed_on (a row with deployed_on NULL is approved or planned, not
-- live). A version without a row is in use from recorded_at.
CREATE TABLE IF NOT EXISTS version_deployment (
    system_id    VARCHAR NOT NULL,    -- profile id, e.g. contoso-health
    version_id   VARCHAR NOT NULL,
    approved_on  DATE,
    approved_by  VARCHAR,
    deployed_on  DATE,
    deployed_by  VARCHAR,
    notes        VARCHAR,
    recorded_at  TIMESTAMP,
    PRIMARY KEY (system_id, version_id)
);

CREATE TABLE IF NOT EXISTS rule (
    rule_id  VARCHAR PRIMARY KEY,
    kind     VARCHAR NOT NULL,        -- signal, coding, setting, edit, payer_policy, quality, pricing, query_template
    module   VARCHAR NOT NULL,        -- inpatient, denials, quality, status, emergency, profee, outpatient, hcc, births,
                                      -- crossrecord, or all (applies to every module)
    title    VARCHAR,
    owner    VARCHAR,                 -- the team that keeps the rule
    citation VARCHAR                  -- the current source; each version's body carries its own
);

CREATE TABLE IF NOT EXISTS rule_version (
    rule_id     VARCHAR NOT NULL,
    version     VARCHAR NOT NULL,     -- FY2027, 2026, 1, 2 ...
    version_id  VARCHAR,              -- the version row that carries this rule version's clocks
    status      VARCHAR NOT NULL,     -- draft, approved, live, retired
    precedence  INTEGER DEFAULT 0,    -- higher wins: a payer policy over the federal rule it narrows
    body        JSON,
    change_note VARCHAR,
    approved_by VARCHAR,
    PRIMARY KEY (rule_id, version)
);

CREATE TABLE IF NOT EXISTS rule_test (
    rule_id  VARCHAR NOT NULL,
    version  VARCHAR NOT NULL,
    test_id  VARCHAR NOT NULL,
    case_ref VARCHAR,                 -- a reference case (c1-medicine ... c5-births) or NULL
    input    JSON,
    expected JSON,
    PRIMARY KEY (rule_id, version, test_id)
);
