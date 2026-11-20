-- How the home reaches a model: the API's address and key, the model, and what it costs.
-- Prices are per million tokens in `currency`; NULL means not known (calls are counted, not priced).
CREATE TABLE connections (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL CHECK (kind IN ('openai', 'anthropic')),
    base_url     TEXT NOT NULL DEFAULT '',
    api_key      TEXT NOT NULL DEFAULT '',
    model        TEXT NOT NULL,
    effort       TEXT NOT NULL DEFAULT '',
    price_in     REAL,
    price_out    REAL,
    price_cached REAL, -- input read from the provider's cache; NULL: the same as price_in
    currency     TEXT NOT NULL DEFAULT 'USD',
    created_at   TEXT NOT NULL
) STRICT;

-- Every call to a model, whether it worked or not: what budgets and the spending page are built from.
CREATE TABLE calls (
    id                 INTEGER PRIMARY KEY,
    at                 INTEGER NOT NULL, -- Unix seconds
    connection_id      INTEGER REFERENCES connections (id) ON DELETE SET NULL,
    connection         TEXT NOT NULL,    -- its name at the time, kept after it is deleted
    model              TEXT NOT NULL,    -- the model that answered
    member             TEXT,             -- who it was for; NULL: the home itself (a test, upkeep)
    purpose            TEXT NOT NULL,    -- test, chat, life, reading, memory...
    by_owner           INTEGER NOT NULL, -- 1: the owner asked for it; 0: the home did it on its own
    input_tokens       INTEGER NOT NULL DEFAULT 0, -- not from the cache
    cache_read_tokens  INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens      INTEGER NOT NULL DEFAULT 0,
    cost               REAL,             -- estimated, in currency; NULL when prices are not known
    currency           TEXT NOT NULL,
    ok                 INTEGER NOT NULL,
    error              TEXT,
    ms                 INTEGER NOT NULL
) STRICT;

CREATE INDEX calls_at ON calls (at);
