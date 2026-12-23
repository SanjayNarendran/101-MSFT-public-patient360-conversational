-- Accuracy lab (owner E3). Each build writes one run; the API reads the latest. Everything is labeled
-- "Synthetic challenge set: detection of planted errors" in the API and the UI.
CREATE TABLE IF NOT EXISTS eval_run (
    run_id          VARCHAR,
    created_ts      TIMESTAMP,
    as_of           TIMESTAMP,   -- every method read the same evidence at this moment
    label           VARCHAR,
    frozen_ok       BOOLEAN,     -- the challenge set matched FROZEN.md
    frozen_differs  JSON,
    cases           INTEGER,
    challenge_cases INTEGER,
    held_out_cases  INTEGER,
    reference_cases INTEGER,
    model           VARCHAR,
    reader          JSON,        -- path A: documents by path, cached calls, rejections
    llm_only        JSON,        -- the LLM-only baseline: answers, cached, errors
    builders        JSON,        -- which code builder and signals ran (E1's or the lab's)
    tokens          JSON,        -- token use recorded in the cache for path A and the LLM-only baseline
    notes           JSON
);

CREATE TABLE IF NOT EXISTS eval_method (
    run_id          VARCHAR,
    method_id       VARCHAR,     -- rules_only, llm_only, hybrid, final_codes, threshold_only
    ord             INTEGER,
    label           VARCHAR,
    description     VARCHAR,
    implementation  VARCHAR
);

CREATE TABLE IF NOT EXISTS eval_metric (
    run_id          VARCHAR,
    method_id       VARCHAR,
    split           VARCHAR,     -- challenge, development, held_out, reference
    view            VARCHAR,     -- coding (codes from the evidence alone), claim (the claim after corrections)
    metric          VARCHAR,
    value           DOUBLE,
    numerator       DOUBLE,
    denominator     DOUBLE,
    detail          JSON
);

CREATE TABLE IF NOT EXISTS eval_family (
    run_id          VARCHAR,
    method_id       VARCHAR,
    split           VARCHAR,
    view            VARCHAR,
    family          VARCHAR,
    label           VARCHAR,
    tp              INTEGER,
    fp              INTEGER,
    fn              INTEGER,
    support         INTEGER,
    "precision"     DOUBLE,
    recall          DOUBLE,
    f1              DOUBLE
);

CREATE TABLE IF NOT EXISTS eval_case (
    run_id          VARCHAR,
    case_id         VARCHAR,
    csn             VARCHAR,
    method_id       VARCHAR,
    view            VARCHAR,
    split           VARCHAR,
    template_id     VARCHAR,
    setting         VARCHAR,
    module          VARCHAR,
    clean           BOOLEAN,
    title           VARCHAR,
    exact           BOOLEAN,
    principal_ok    BOOLEAN,
    tp              INTEGER,
    fp              INTEGER,
    fn              INTEGER,
    invalid         INTEGER,
    unsupported     INTEGER,
    uncited         INTEGER,
    queries_correct INTEGER,
    queries_missed  INTEGER,
    queries_extra   INTEGER,
    planted         INTEGER,
    detected        INTEGER,
    drg_method      VARCHAR,
    drg_truth       VARCHAR,
    drg_match       BOOLEAN,
    price_method    DOUBLE,
    price_truth     DOUBLE,
    dollars_delta   DOUBLE,
    result          JSON,        -- the scored comparison (score.score_case)
    output          JSON         -- what the method produced: codes with evidence, queries, builder
);

CREATE TABLE IF NOT EXISTS eval_extraction (
    run_id          VARCHAR,
    extractor       VARCHAR,     -- path_a (the model), fallback (deterministic), e1_note_rules
    split           VARCHAR,
    mentions        INTEGER,
    found           INTEGER,
    recall          DOUBLE,
    with_assertion  INTEGER,
    assertion_correct INTEGER,
    assertion_accuracy DOUBLE,
    spans           INTEGER,
    documents       INTEGER,
    rejected        INTEGER,
    provider_spans  INTEGER,
    detail          JSON
);

CREATE TABLE IF NOT EXISTS eval_extraction_case (
    run_id          VARCHAR,
    extractor       VARCHAR,
    case_id         VARCHAR,
    split           VARCHAR,
    mentions        INTEGER,
    found           INTEGER,
    assertion_correct INTEGER,
    detail          JSON
);

CREATE TABLE IF NOT EXISTS eval_failure (
    run_id          VARCHAR,
    failure_id      VARCHAR,
    method_id       VARCHAR,
    case_id         VARCHAR,
    split           VARCHAR,
    kind            VARCHAR,     -- invalid_code, not_valid_on_date, needs_more_characters, wrong_specificity,
                                 -- unsupported_code, from_labs_or_transcript, missed_error, missed_query, drg_mismatch
    code            VARCHAR,
    summary         VARCHAR,
    detail          JSON
);

CREATE TABLE IF NOT EXISTS eval_published (
    source_id       VARCHAR,
    study           VARCHAR,
    url             VARCHAR,
    task            VARCHAR,
    result          VARCHAR,
    data_kind       VARCHAR,
    comparable_to   VARCHAR,
    method_kind     VARCHAR,
    figures         JSON,
    checked         DATE,
    source          VARCHAR
);

-- Columns added after the first runs of this schema.
ALTER TABLE eval_metric ADD COLUMN IF NOT EXISTS view VARCHAR;
ALTER TABLE eval_family ADD COLUMN IF NOT EXISTS view VARCHAR;
ALTER TABLE eval_case ADD COLUMN IF NOT EXISTS view VARCHAR;
