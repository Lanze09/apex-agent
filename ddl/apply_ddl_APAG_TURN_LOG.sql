-- ============================================================================
-- APPLY: turn action-log + checkpoint tables (checkpoint / resume / forensics)
-- ----------------------------------------------------------------------------
-- Two new tables under CC_CONVERSION, both keyed to a chat turn (request_id) and
-- its session. Purely additive — nothing existing is touched.
--
--   APAG_TURN_CHECKPOINT  one live row per turn: the resumable state (the full
--                         messages[] JSON at the last clean tool-round boundary),
--                         so a failed/interrupted turn can resume instead of
--                         restarting. Cleared when the turn succeeds.
--   APAG_TURN_STEP        append-only action log: one row per tool round (what
--                         the agent did, inputs, result status). Powers the
--                         "what exactly failed" detail in the UI + on-demand
--                         forensic report.
--
-- Retention (enforced in app code, not here): only the last 3 turns per session
-- are kept; older rows are pruned on each new turn + by the sweeper. The
-- ON DELETE CASCADE below also purges both tables when a session is deleted.
-- ============================================================================

CREATE TABLE CC_CONVERSION.APAG_TURN_CHECKPOINT (
    request_id        VARCHAR2(64)  NOT NULL,
    session_id        VARCHAR2(36)  NOT NULL,
    round_no          NUMBER(6)     DEFAULT 0 NOT NULL,   -- completed tool rounds so far
    messages_json     CLOB          NOT NULL,             -- full messages[] at last clean boundary
    accumulated_text  CLOB,                               -- assistant text streamed so far
    tokens_in         NUMBER(12)    DEFAULT 0,
    tokens_out        NUMBER(12)    DEFAULT 0,
    status            VARCHAR2(12)  DEFAULT 'OPEN' NOT NULL,  -- OPEN | RESUMABLE | DONE
    auto_resumed      CHAR(1)       DEFAULT 'N' NOT NULL,     -- has the one free auto-resume been used?
    created_at        VARCHAR2(50)  NOT NULL,
    updated_at        VARCHAR2(50)  NOT NULL,
    CONSTRAINT pk_apag_ckpt      PRIMARY KEY (request_id),
    CONSTRAINT ck_apag_ckpt_stat CHECK (status IN ('OPEN','RESUMABLE','DONE')),
    CONSTRAINT ck_apag_ckpt_auto CHECK (auto_resumed IN ('Y','N')),
    CONSTRAINT fk_apag_ckpt_sid  FOREIGN KEY (session_id)
        REFERENCES CC_CONVERSION.APAG_SESSIONS(session_id) ON DELETE CASCADE
);
CREATE INDEX idx_apag_ckpt_sid ON CC_CONVERSION.APAG_TURN_CHECKPOINT(session_id, created_at);

CREATE TABLE CC_CONVERSION.APAG_TURN_STEP (
    step_id         VARCHAR2(36)  NOT NULL,
    request_id      VARCHAR2(64)  NOT NULL,
    session_id      VARCHAR2(36)  NOT NULL,
    round_no        NUMBER(6)     NOT NULL,
    kind            VARCHAR2(8)   NOT NULL,               -- 'llm' | 'tool'
    tool_name       VARCHAR2(80),
    tool_input      CLOB,
    result_status   VARCHAR2(8),                          -- 'ok' | 'error'
    result_summary  CLOB,                                 -- truncated tool output / text
    started_at      VARCHAR2(50)  NOT NULL,
    ended_at        VARCHAR2(50),
    error_msg       VARCHAR2(2000),
    CONSTRAINT pk_apag_step      PRIMARY KEY (step_id),
    CONSTRAINT ck_apag_step_kind CHECK (kind IN ('llm','tool')),
    CONSTRAINT fk_apag_step_sid  FOREIGN KEY (session_id)
        REFERENCES CC_CONVERSION.APAG_SESSIONS(session_id) ON DELETE CASCADE
);
CREATE INDEX idx_apag_step_req ON CC_CONVERSION.APAG_TURN_STEP(request_id);
CREATE INDEX idx_apag_step_sid ON CC_CONVERSION.APAG_TURN_STEP(session_id, request_id);
