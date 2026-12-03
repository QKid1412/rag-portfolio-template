-- 0001: the portfolio's own data, moved out of JSON files.
--
-- Portable between Postgres and SQLite. JSON columns are TEXT. Times are
-- Unix seconds (BIGINT) except where the app already uses ISO text.

-- The site: one row. Settings, branding, owner and footer are each one JSON
-- document, edited whole by the console.
CREATE TABLE site (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    settings TEXT NOT NULL,
    branding TEXT NOT NULL,
    owner TEXT NOT NULL,
    footer TEXT NOT NULL,
    updated_at BIGINT NOT NULL
);

-- Access tiers ("levels" in the code).
CREATE TABLE tiers (
    id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    access TEXT NOT NULL CHECK (access IN ('public', 'challenge', 'invitation')),
    enabled BOOLEAN NOT NULL,
    listed BOOLEAN NOT NULL,
    required_correct INTEGER NOT NULL,
    require_all BOOLEAN NOT NULL,
    access_days INTEGER,
    -- subtitle, description, accent
    details TEXT NOT NULL
);
CREATE INDEX tiers_position ON tiers (position);

-- A challenge tier's questions. `body` is the whole question, including the
-- expected answer: this table is never exposed to visitors.
CREATE TABLE challenges (
    tier_id TEXT NOT NULL REFERENCES tiers (id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    position INTEGER NOT NULL,
    enabled BOOLEAN NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (tier_id, id)
);

-- Invitations. Only the SHA-256 of a code is stored.
CREATE TABLE invitations (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    code_hash TEXT NOT NULL UNIQUE,
    code_hint TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    expires_at BIGINT,
    revoked_at BIGINT,
    uses INTEGER NOT NULL DEFAULT 0,
    last_used_at BIGINT
);

CREATE TABLE invitation_tiers (
    invitation_id TEXT NOT NULL REFERENCES invitations (id) ON DELETE CASCADE,
    tier_id TEXT NOT NULL REFERENCES tiers (id) ON DELETE CASCADE,
    PRIMARY KEY (invitation_id, tier_id)
);
CREATE INDEX invitation_tiers_tier ON invitation_tiers (tier_id);

-- Document metadata. The files and their vectors live elsewhere.
--
-- tier_id has no foreign key on purpose: a document whose tier is deleted
-- must stay closed. ON DELETE SET NULL would make it "unassigned", which
-- means the first public tier, which would publish it.
CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    display_name TEXT NOT NULL,
    stored_filename TEXT NOT NULL,
    size_bytes BIGINT NOT NULL,
    chunk_count INTEGER NOT NULL,
    summary TEXT,
    tier_id TEXT,
    -- Reserved for one invitation. Deleting a reserved invitation is refused.
    invitation_id TEXT REFERENCES invitations (id) ON DELETE RESTRICT,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    -- Anything else the app records (content-folder source and hash).
    extra TEXT NOT NULL
);
CREATE INDEX documents_tier ON documents (tier_id);
CREATE INDEX documents_invitation ON documents (invitation_id);

-- What the owner sees about visitors: no IP, user agent, or typed text.
CREATE TABLE visitors (
    visitor_id TEXT PRIMARY KEY,
    first_seen BIGINT NOT NULL,
    last_seen BIGINT NOT NULL,
    solved INTEGER NOT NULL,
    open_tiers TEXT NOT NULL,
    invitations TEXT NOT NULL,
    last_event TEXT NOT NULL
);
CREATE INDEX visitors_last_seen ON visitors (last_seen);

-- Questions visitors asked. `visitor` is a salted hash.
CREATE TABLE visitor_questions (
    id TEXT PRIMARY KEY,
    asked_at TEXT NOT NULL,
    question TEXT NOT NULL,
    visitor TEXT NOT NULL,
    state TEXT NOT NULL,
    answered BOOLEAN NOT NULL,
    provider TEXT NOT NULL,
    tier_ids TEXT NOT NULL,
    document_ids TEXT NOT NULL,
    mode TEXT NOT NULL,
    evidence TEXT NOT NULL
);
CREATE INDEX visitor_questions_asked_at ON visitor_questions (asked_at);

-- AI provider choices. There is deliberately no column for an API key: with a
-- database the key comes only from the OPENAI_API_KEY environment variable.
CREATE TABLE ai_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    provider TEXT,
    model TEXT,
    embedding_model TEXT,
    use_local_embeddings BOOLEAN
);
