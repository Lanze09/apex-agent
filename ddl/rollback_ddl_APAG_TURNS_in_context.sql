-- ============================================================================
-- ROLLBACK: remove the in_context flag from CC_CONVERSION.APAG_TURNS
-- ----------------------------------------------------------------------------
-- Reverses apply_ddl_APAG_TURNS_in_context.sql. Dropping the column also drops
-- its inline CHECK constraint. No other data is touched.
--
-- NOTE: after rollback you must also revert the application code that writes /
-- reads in_context (memory.save_turn, memory.load_turns, memory.load_display_turns,
-- compact.compact_session) — otherwise inserts referencing the column will fail.
-- ============================================================================

ALTER TABLE CC_CONVERSION.APAG_TURNS DROP COLUMN in_context;
