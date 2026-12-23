-- Change watch (owner CW). The first three tables are the data contract in SPEC section 3.6; the last three are the
-- change watch's own bookkeeping (check log, item history, parser state) and are read only through ccc.changewatch.

-- Every publisher the change watch follows. method 'email' with polling_allowed = false marks sources whose terms or
-- robots.txt forbid polling; they are followed by email subscription and never fetched.
CREATE TABLE IF NOT EXISTS cw_source (
    source_id        VARCHAR PRIMARY KEY,
    name             VARCHAR,
    family           VARCHAR,   -- federal, code_sets, quality, state, payers, clinical, internal
    method           VARCHAR,   -- api, sitemap, file, rss, json_index, page, email
    url              VARCHAR,
    cadence_minutes  INTEGER,
    last_checked_ts  TIMESTAMP,
    last_status      VARCHAR,   -- ok (something changed), no_change, failed, skipped
    last_error       VARCHAR,
    next_check_ts    TIMESTAMP,
    etag             VARCHAR,   -- kept only where the publisher's validators can be trusted
    last_modified    VARCHAR,
    polling_allowed  BOOLEAN
);

-- One row per stored snapshot. path is relative to data/changewatch/snapshots; the raw bytes are gzip'd at path and
-- the normalized text sits next to it with the suffix .txt instead of .raw.gz.
CREATE TABLE IF NOT EXISTS cw_snapshot (
    source_id          VARCHAR,
    fetched_ts         TIMESTAMP,
    sha256             VARCHAR,   -- of the raw bytes
    normalized_sha256  VARCHAR,   -- of the normalized text (main content, whitespace and boilerplate stripped)
    path               VARCHAR
);

CREATE TABLE IF NOT EXISTS cw_item (
    item_id           VARCHAR PRIMARY KEY,
    source_id         VARCHAR,
    title             VARCHAR,
    kind              VARCHAR,   -- final, proposed, correction, bulletin, guidance, meeting, expected
    published_on      DATE,
    effective_on      DATE,
    comment_close_on  DATE,
    status            VARCHAR,   -- detected, needs_review, confirmed, dismissed
    affects           JSON,      -- letters: F facility coding, P professional billing, Q quality reporting,
                                 -- V vital records, Y payers, C documentation
    modules           JSON,      -- module keys from SPEC 3.5
    summary           VARCHAR,
    quote             VARCHAR,   -- verbatim from the source snapshot
    url               VARCHAR,
    detected_ts       TIMESTAMP,
    reviewed_by       VARCHAR,
    lifecycle_id      VARCHAR,   -- links proposal, proposed rule, final rule and correction
    impact            JSON,      -- {calc, params, status, counts, basis, note, computed_ts}
    readiness         JSON,      -- {rule_drafted, tests_passing, approved, staff_told}
    read_by           VARCHAR    -- parser, llm
);

-- Every check of every source, kept apart by outcome (a failed check never reads as "no change").
CREATE TABLE IF NOT EXISTS cw_check (
    source_id         VARCHAR,
    started_ts        TIMESTAMP,
    finished_ts       TIMESTAMP,
    status            VARCHAR,   -- ok, no_change, failed, skipped
    http_status       INTEGER,
    error             VARCHAR,
    items_new         INTEGER,
    items_updated     INTEGER,
    requests          INTEGER,
    normalized_sha256 VARCHAR,
    detail            JSON
);

-- Append-only history of each item: detected, updated, seeded, confirmed_by, llm_read, llm_rejected, llm_skipped,
-- review, readiness, overdue. The API builds "proposed" dates, "confirmed_by" links and notes from it.
CREATE TABLE IF NOT EXISTS cw_item_event (
    item_id  VARCHAR,
    ts       TIMESTAMP,
    event    VARCHAR,
    actor    VARCHAR,
    detail   JSON
);

-- Structured fields each parser compares between checks (sitemap lastmod by URL, link lists, versions, validators).
CREATE TABLE IF NOT EXISTS cw_state (
    source_id   VARCHAR PRIMARY KEY,
    value       JSON,
    updated_ts  TIMESTAMP
);

-- Items waiting for the LLM reader (pages and bulletins). A row leaves the queue once the item is read, rejected or
-- ruled out for the model; while the Copilot SDK is unavailable it stays and its attempts count up.
CREATE TABLE IF NOT EXISTS cw_read_queue (
    item_id          VARCHAR PRIMARY KEY,
    queued_ts        TIMESTAMP,
    reason           VARCHAR,   -- new, revised, changed
    read_url         VARCHAR,
    text_path        VARCHAR,   -- a stored excerpt to read instead of fetching the page (page diffs)
    attempts         INTEGER,
    last_attempt_ts  TIMESTAMP,
    last_note        VARCHAR
);
