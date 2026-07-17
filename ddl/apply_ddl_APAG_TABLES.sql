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
    CONSTRAINT pk_apag_turns     PRIMARY KEY (turn_id),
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
