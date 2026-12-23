-- Actions and their lifecycle (SPEC 3.5). Owner: E2 (ccc/actions).
-- action and action_event carry the SPEC's columns first; the columns after them are additions (SPEC 5.2: fields may be
-- added, never renamed). The other tables are E2's own bookkeeping.

CREATE TABLE IF NOT EXISTS action (
    action_id          VARCHAR,
    kind               VARCHAR,    -- cdi_query, coding_change, claim_hold, replacement_claim, void_claim, appeal,
                                   -- charge_correction, quality_fix, birth_certificate_correction, problem_list_add
    finding_ids        JSON,
    tier               VARCHAR,    -- auto, approve, escalate
    target_system      VARCHAR,    -- epic:coding, epic:inbasket, clearinghouse:837P, payer:<payer_id>, cms:hqr, ...
    state              VARCHAR,    -- drafted, approved, submitted, acknowledged, rejected, retrying, done, withdrawn,
                                   -- reversed
    drafted_ts         TIMESTAMP,
    approved_by        VARCHAR,
    approved_ts        TIMESTAMP,
    submitted_ts       TIMESTAMP,
    payload            JSON,
    receipt            JSON,       -- inputs, checks with rule versions, the target system's response, model and tokens
    model              VARCHAR,    -- the model that drafted text, when one did
    tokens             INTEGER,
    summary            VARCHAR,
    csn                VARCHAR,
    hsp_account_id     VARCHAR,
    hospital_id        VARCHAR,
    payer_id           VARCHAR,
    module             VARCHAR,
    case_id            VARCHAR,
    record             VARCHAR,    -- the record the action corrects (facility_claim, pro_claim, ecqm, ...)
    policy_group       VARCHAR,    -- the validated simple group that lets the agent act alone, if any
    tier_reason        VARCHAR,
    dollars            DOUBLE,     -- the record's change from one repricing with every proposed change (never a sum)
    veto_until         TIMESTAMP,  -- Auto mode: when the agent sends it unless someone stops it
    attempts           INTEGER,    -- submissions so far
    depends_on         JSON,       -- action ids whose outcome this one waits for before it is sent
    reverses           VARCHAR,    -- the action this one reverses
    reversed_by        VARCHAR,
    lifecycle          JSON,       -- scripted future steps for a demo (SPEC 5.2; c3)
    expected_sequence  JSON,       -- reference cases: the states expected.json lists
    origin             VARCHAR,    -- build, answer (drafted from a query's answer), reversal, runtime
    updated_ts         TIMESTAMP
);

-- The agent's ranking of a population action (dollars at stake both ways, the nearest deadline, compliance and quality
-- risk); higher first. The reasons are in receipt.priority.
ALTER TABLE action ADD COLUMN IF NOT EXISTS priority DOUBLE;

CREATE TABLE IF NOT EXISTS action_event (
    action_id  VARCHAR,
    ts         TIMESTAMP,
    state      VARCHAR,           -- the state after the event (an event can keep the state, e.g. a veto window opening)
    detail     JSON,
    seq        BIGINT,            -- order of events, several of which can share a second
    actor      VARCHAR            -- agent, person, the connector's name, scheduler
);

-- System-wide settings: mode (approval or auto) and pace (demo or real).
CREATE TABLE IF NOT EXISTS action_setting (
    key         VARCHAR,
    value       JSON,
    updated_ts  TIMESTAMP,
    updated_by  VARCHAR
);

-- Answers the simulated target systems still owe (an acknowledgment, a 277CA, a provider's answer, an 835).
CREATE TABLE IF NOT EXISTS action_due (
    due_key     VARCHAR,          -- action_id:attempt:step, so a step is never applied twice
    action_id   VARCHAR,
    attempt     INTEGER,
    step        VARCHAR,
    due_ts      TIMESTAMP,
    detail      JSON,
    created_ts  TIMESTAMP,
    done_ts     TIMESTAMP,
    outcome     VARCHAR
);

-- The scheduler reads what is due by time.
CREATE INDEX IF NOT EXISTS action_due_due_ts ON action_due (due_ts);

-- Every call to a simulated target system, by idempotency key: a repeated key gets the stored answer back.
CREATE TABLE IF NOT EXISTS connector_call (
    idempotency_key  VARCHAR,
    action_id        VARCHAR,
    target_system    VARCHAR,
    attempt          INTEGER,
    ts               TIMESTAMP,
    request          JSON,
    response         JSON,
    replays          INTEGER
);

-- Drafts the checks stopped (a query that fails the 2026 AHIMA/ACDIS template is never drafted).
CREATE TABLE IF NOT EXISTS action_blocked (
    block_id     VARCHAR,
    kind         VARCHAR,
    csn          VARCHAR,
    finding_ids  JSON,
    checks       JSON,
    draft        JSON,
    ts           TIMESTAMP
);

-- Claims made here (round 3, ccc.actions.claims): a new version of a claim that hasn't gone out, a replacement
-- (frequency 7) of one that has, or a new claim. One row per claim id and version; the claim JSON holds its header,
-- parties, lines, changes and expected payment.
CREATE TABLE IF NOT EXISTS claim_work (
    claim_id        VARCHAR,
    version         INTEGER,
    kind            VARCHAR,    -- 837I, 837P
    mode            VARCHAR,    -- update, replacement, new
    status          VARCHAR,    -- draft, submitted, accepted, rejected, paid, discarded
    csn             VARCHAR,
    hsp_account_id  VARCHAR,
    pat_id          VARCHAR,
    base_claim_id   VARCHAR,    -- the claim it updates or replaces
    claim           JSON,
    applied         JSON,       -- finding ids accepted on it
    added           JSON,       -- code_row_ids put on it
    actions         JSON,       -- the claim-correction actions it finished, as they were before
    history         JSON,
    next_step       VARCHAR,    -- the simulated submission's next answer: 999, 277ca, 835
    next_due_ts     TIMESTAMP,
    created_ts      TIMESTAMP,
    updated_ts      TIMESTAMP,
    submitted_ts    TIMESTAMP
);

-- A finding accepted on a claim made here (the engines show it as "Accepted, on draft claim X").
CREATE TABLE IF NOT EXISTS claim_link (
    finding_id    VARCHAR,
    claim_id      VARCHAR,
    version       INTEGER,
    mode          VARCHAR,
    claim_status  VARCHAR,      -- draft, submitted, accepted, rejected, paid, discarded
    action_id     VARCHAR,
    ts            TIMESTAMP
);
