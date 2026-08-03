-- =============================================================================
-- Apex Agent — apply DDL
-- Schema : CC_CONVERSION
-- Tables : APAG_SESSIONS, APAG_TURNS, APAG_MEMORY
-- Oracle 23ai (Vector column on APAG_MEMORY for future embeddings)
-- =============================================================================

-- Chat sessions
CREATE TABLE CC_CONVERSION.APAG_SESSIONS (
    session_id      VARCHAR2(36)    NOT NULL,
    title           VARCHAR2(255)   DEFAULT 'New Chat',
    created_at      VARCHAR2(50)    NOT NULL,
    last_active_at  VARCHAR2(50)    NOT NULL,
    CONSTRAINT pk_apag_sessions PRIMARY KEY (session_id)
);

-- Conversation turns (user + assistant messages)
CREATE TABLE CC_CONVERSION.APAG_TURNS (
    turn_id         VARCHAR2(36)    NOT NULL,
    session_id      VARCHAR2(36)    NOT NULL,
    role            VARCHAR2(20)    NOT NULL,   -- 'user' | 'assistant'
    content         CLOB            NOT NULL,
    created_at      VARCHAR2(50)    NOT NULL,
    tokens_in       NUMBER(10)      DEFAULT 0,
    tokens_out      NUMBER(10)      DEFAULT 0,
    in_context      VARCHAR2(1)     DEFAULT 'Y' NOT NULL,  -- 'Y' feeds model context; 'N' = on-screen history only (post-compaction)
    CONSTRAINT pk_apag_turns     PRIMARY KEY (turn_id),
    CONSTRAINT ck_apag_turns_inctx CHECK (in_context IN ('Y','N')),
    CONSTRAINT fk_apag_turns_sid FOREIGN KEY (session_id)
        REFERENCES CC_CONVERSION.APAG_SESSIONS(session_id) ON DELETE CASCADE
);
CREATE INDEX idx_apag_turns_sid ON CC_CONVERSION.APAG_TURNS(session_id);

-- Long-term memory — vector-ready (Oracle 23ai VECTOR type; nullable until embeddings enabled)
CREATE TABLE CC_CONVERSION.APAG_MEMORY (
    memory_id       VARCHAR2(36)    NOT NULL,
    session_id      VARCHAR2(36),
    content         CLOB            NOT NULL,
    tags            VARCHAR2(500),
    created_at      VARCHAR2(50)    NOT NULL,
    embedding       VECTOR(1536, FLOAT32),
    CONSTRAINT pk_apag_memory PRIMARY KEY (memory_id)
);
CREATE INDEX idx_apag_memory_sid ON CC_CONVERSION.APAG_MEMORY(session_id);

-- Turn action-log + checkpoint (checkpoint / resume / forensics) — see
-- ddl/apply_ddl_APAG_TURN_LOG.sql and docs/DESIGN_turn_checkpoint_resume.md.
-- Retention: last 3 turns/session (enforced in app code). ON DELETE CASCADE purges on session delete.
CREATE TABLE CC_CONVERSION.APAG_TURN_CHECKPOINT (
    request_id        VARCHAR2(64)  NOT NULL,
    session_id        VARCHAR2(36)  NOT NULL,
    round_no          NUMBER(6)     DEFAULT 0 NOT NULL,
    messages_json     CLOB          NOT NULL,
    accumulated_text  CLOB,
    tokens_in         NUMBER(12)    DEFAULT 0,
    tokens_out        NUMBER(12)    DEFAULT 0,
    status            VARCHAR2(12)  DEFAULT 'OPEN' NOT NULL,
    auto_resumed      CHAR(1)       DEFAULT 'N' NOT NULL,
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
    kind            VARCHAR2(8)   NOT NULL,
    tool_name       VARCHAR2(80),
    tool_input      CLOB,
    result_status   VARCHAR2(8),
    result_summary  CLOB,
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
