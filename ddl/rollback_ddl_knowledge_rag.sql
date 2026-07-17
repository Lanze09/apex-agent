-- =============================================================================
-- ROLLBACK — Remove Knowledge RAG + Graph tables
-- Drops: APAG_KB_VECTORS, APAG_KB_CHUNKS, APAG_KB_DOCS,
--        APAG_KG_EDGES, APAG_KG_NODES
-- All knowledge data is lost; chat sessions/turns are unaffected.
-- =============================================================================

DROP TABLE CC_CONVERSION.APAG_KG_EDGES    CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_KG_NODES    CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_KB_VECTORS  CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_KB_CHUNKS   CASCADE CONSTRAINTS PURGE;
DROP TABLE CC_CONVERSION.APAG_KB_DOCS     CASCADE CONSTRAINTS PURGE;

COMMIT;
