-- ============================================================================
-- APPLY: add in_context flag to CC_CONVERSION.APAG_TURNS
-- ----------------------------------------------------------------------------
-- Purpose: separate what the MODEL sees from what the SCREEN shows.
--   'Y' = this turn feeds the model's context window (default, current behaviour)
--   'N' = keep this turn for on-screen history only (set on pre-compaction turns)
--
-- Why: compaction used to DELETE turns, which wiped the visible transcript.
-- It now flags older turns 'N' instead, so the bubbles stay on screen while the
-- model receives only the compact summary + everything since.
--
-- Safety: purely additive. DEFAULT 'Y' NOT NULL backfills every existing row to
-- 'Y' (metadata-only in Oracle 12c+), so all current turns remain visible AND
-- in-context. No data is modified or removed. Backward compatible: existing
-- code that ignores the column is unaffected.
-- ============================================================================

ALTER TABLE CC_CONVERSION.APAG_TURNS
  ADD (in_context VARCHAR2(1) DEFAULT 'Y' NOT NULL
       CONSTRAINT ck_apag_turns_inctx CHECK (in_context IN ('Y','N')));

-- (No backfill statement needed — the DEFAULT populates existing rows with 'Y'.)
