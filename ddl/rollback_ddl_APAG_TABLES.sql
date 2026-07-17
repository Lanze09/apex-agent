-- =============================================================================
-- Apex Agent — rollback DDL
-- Drops all three APAG_* tables in reverse dependency order.
-- =============================================================================

DROP TABLE CC_CONVERSION.APAG_MEMORY   CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_TURNS    CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_SESSIONS CASCADE CONSTRAINTS PURGE;
