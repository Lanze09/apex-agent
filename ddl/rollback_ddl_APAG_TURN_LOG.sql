-- ============================================================================
-- ROLLBACK: drop the turn action-log + checkpoint tables
-- ----------------------------------------------------------------------------
-- Reverses apply_ddl_APAG_TURN_LOG.sql. Dropping the tables also drops their
-- indexes and constraints. No other data is touched. Safe to run if the
-- checkpoint/resume feature is backed out.
--
-- (Revert the paired application code too — the checkpoint/step writers and the
--  resume path — otherwise inserts referencing these tables will fail.)
-- ============================================================================

DROP TABLE CC_CONVERSION.APAG_TURN_STEP        CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_TURN_CHECKPOINT  CASCADE CONSTRAINTS PURGE;
