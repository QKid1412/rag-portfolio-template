-- A copy of each uploaded document's search index: its text chunks and their
-- vectors, so a host that wipes its disk doesn't re-embed everything at each
-- start (app/rag/saved_index.py). Only a cache: any row can be rebuilt from
-- the original file. One row per document, so a copy is never half-written.
-- A copy holds the document's text, so it goes when the document does.
-- `recipe` says which embedding model and chunking made it.
CREATE TABLE search_index (
    document_id TEXT PRIMARY KEY REFERENCES documents (id) ON DELETE CASCADE,
    recipe TEXT NOT NULL,
    chunks TEXT NOT NULL,
    saved_at BIGINT NOT NULL
);
