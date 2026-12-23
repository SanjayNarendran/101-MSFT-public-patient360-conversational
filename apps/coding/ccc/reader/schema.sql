-- Path A output (owner E3). One row per document read and one per kept span; build/build_reader.py replaces an
-- encounter's rows each time it runs. The same data is in data/llm-cache/reader/encounters/<csn>.json.
CREATE TABLE IF NOT EXISTS reader_doc (
    csn               VARCHAR,
    case_id           VARCHAR,
    source            VARCHAR,     -- reference_case, challenge, database
    doc_id            VARCHAR,     -- note:<note_id> or transcript:<transcript_id>
    kind              VARCHAR,     -- note, transcript
    note_id           VARCHAR,
    transcript_id     VARCHAR,
    author_role       VARCHAR,
    provider_documentation BOOLEAN,
    path              VARCHAR,     -- llm, fallback
    model             VARCHAR,
    cached            BOOLEAN,     -- the answer came from data/llm-cache/reader/calls
    cache_key         VARCHAR,
    text_sha256       VARCHAR,
    input_tokens      INTEGER,
    output_tokens     INTEGER,
    cache_read_tokens INTEGER,
    latency_ms        INTEGER,
    spans_offered     INTEGER,
    spans_kept        INTEGER,
    rejected          INTEGER,
    rejected_detail   JSON,
    cleared_values    INTEGER,
    error             VARCHAR,
    created_ts        TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reader_span (
    span_id           VARCHAR,
    csn               VARCHAR,
    case_id           VARCHAR,
    doc_id            VARCHAR,
    source            VARCHAR,     -- note, transcript
    note_id           VARCHAR,
    transcript_id     VARCHAR,
    turn              INTEGER,
    start_char        INTEGER,
    end_char          INTEGER,
    text              VARCHAR,
    concept           VARCHAR,
    kind              VARCHAR,     -- condition, symptom, finding, procedure
    assertion         VARCHAR,     -- present, absent, possible, historical, family
    episode           VARCHAR,     -- antepartum, intrapartum, postpartum
    onset             VARCHAR,     -- present_on_admission, after_admission, unknown
    condition_date    DATE,
    documented_ts     TIMESTAMP,
    acuity            VARCHAR,
    severity          VARCHAR,
    laterality        VARCHAR,
    site              VARCHAR,
    organism          VARCHAR,
    due_to            JSON,
    qualifiers        JSON,
    index_terms       JSON,
    speaker_role      VARCHAR,
    author_role       VARCHAR,
    provider_documentation BOOLEAN,
    fetus             VARCHAR,
    ga_weeks          INTEGER,
    ga_days           INTEGER,
    section           VARCHAR,
    path              VARCHAR,     -- llm, fallback
    model             VARCHAR,
    created_ts        TIMESTAMP
);
