-- =============================================================================
-- APPLY — Knowledge RAG + Graph tables for Apex Agent self-learning
-- Tables: APAG_KB_DOCS, APAG_KB_CHUNKS, APAG_KB_VECTORS,
--         APAG_KG_NODES, APAG_KG_EDGES
-- Oracle 26ai native VECTOR(384, FLOAT32) + INMEMORY NEIGHBOR GRAPH index
-- =============================================================================

-- 1. Source documents
CREATE TABLE CC_CONVERSION.APAG_KB_DOCS (
  doc_id      NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_path VARCHAR2(1000) NOT NULL,        -- file path or 'self-learned'
  title       VARCHAR2(500),
  category    VARCHAR2(50),                   -- lesson|strategy|pattern|standard|system|self
  content     CLOB,
  checksum    VARCHAR2(64),                   -- SHA256 for change detection
  created_at  TIMESTAMP DEFAULT SYSTIMESTAMP,
  updated_at  TIMESTAMP DEFAULT SYSTIMESTAMP
);

-- 2. Text chunks (split from docs at heading/paragraph boundaries)
CREATE TABLE CC_CONVERSION.APAG_KB_CHUNKS (
  chunk_id    NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  doc_id      NUMBER NOT NULL
                REFERENCES CC_CONVERSION.APAG_KB_DOCS(doc_id) ON DELETE CASCADE,
  chunk_seq   NUMBER NOT NULL,
  chunk_text  CLOB NOT NULL,
  heading     VARCHAR2(500),                  -- nearest ## heading above this chunk
  metadata    VARCHAR2(4000),                 -- JSON: {tools:[], errors:[], keywords:[]}
  created_at  TIMESTAMP DEFAULT SYSTIMESTAMP
);

-- 3. Vector embeddings (384-dim, all-MiniLM-L6-v2)
CREATE TABLE CC_CONVERSION.APAG_KB_VECTORS (
  vector_id   NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  chunk_id    NUMBER NOT NULL
                REFERENCES CC_CONVERSION.APAG_KB_CHUNKS(chunk_id) ON DELETE CASCADE,
  embedding   VECTOR(384, FLOAT32) NOT NULL,
  created_at  TIMESTAMP DEFAULT SYSTIMESTAMP
);

-- 4. Knowledge graph nodes
CREATE TABLE CC_CONVERSION.APAG_KG_NODES (
  node_id     NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  node_type   VARCHAR2(50),                   -- tool|error|pattern|concept|strategy|lesson
  label       VARCHAR2(200) NOT NULL,
  doc_id      NUMBER
                REFERENCES CC_CONVERSION.APAG_KB_DOCS(doc_id) ON DELETE SET NULL,
  created_at  TIMESTAMP DEFAULT SYSTIMESTAMP
);

-- 5. Knowledge graph edges
CREATE TABLE CC_CONVERSION.APAG_KG_EDGES (
  edge_id      NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  from_node    NUMBER NOT NULL
                 REFERENCES CC_CONVERSION.APAG_KG_NODES(node_id) ON DELETE CASCADE,
  to_node      NUMBER NOT NULL
                 REFERENCES CC_CONVERSION.APAG_KG_NODES(node_id) ON DELETE CASCADE,
  relationship VARCHAR2(100),                 -- solves|related_to|uses|caused_by|prevents|implements
  weight       NUMBER DEFAULT 1.0,
  created_at   TIMESTAMP DEFAULT SYSTIMESTAMP
);

-- Useful indexes
CREATE INDEX apag_kb_chunks_doc ON CC_CONVERSION.APAG_KB_CHUNKS(doc_id);
CREATE INDEX apag_kb_vectors_chunk ON CC_CONVERSION.APAG_KB_VECTORS(chunk_id);
CREATE UNIQUE INDEX apag_kb_docs_path ON CC_CONVERSION.APAG_KB_DOCS(source_path);
CREATE INDEX apag_kg_nodes_label ON CC_CONVERSION.APAG_KG_NODES(UPPER(label));
CREATE INDEX apag_kg_edges_from ON CC_CONVERSION.APAG_KG_EDGES(from_node);
CREATE INDEX apag_kg_edges_to ON CC_CONVERSION.APAG_KG_EDGES(to_node);

-- Vector index for fast approximate nearest-neighbor search
CREATE VECTOR INDEX apag_kb_vec_idx
  ON CC_CONVERSION.APAG_KB_VECTORS(embedding)
  ORGANIZATION INMEMORY NEIGHBOR GRAPH
  DISTANCE COSINE
  WITH TARGET ACCURACY 95;

COMMIT;
