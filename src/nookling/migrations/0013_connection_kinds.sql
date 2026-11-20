-- rebuild: connections, so that plugins can add kinds of connection (n4-takeover.md, 1 and 2).
-- The kind is no longer limited here (the app checks it against the built-in kinds and the plugins that are on),
-- and a connection can name a command to run (the CLI subscriptions) instead of an address.
CREATE TABLE connections_new (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL,
    base_url     TEXT NOT NULL DEFAULT '',
    api_key      TEXT NOT NULL DEFAULT '',
    model        TEXT NOT NULL,
    effort       TEXT NOT NULL DEFAULT '',
    price_in     REAL,
    price_out    REAL,
    price_cached REAL, -- input read from the provider's cache; NULL: the same as price_in
    currency     TEXT NOT NULL DEFAULT 'USD',
    created_at   TEXT NOT NULL,
    command      TEXT NOT NULL DEFAULT '' -- a CLI connection: the program to run; empty: found on PATH
) STRICT;
INSERT INTO connections_new (id, name, kind, base_url, api_key, model, effort, price_in, price_out, price_cached,
                             currency, created_at)
    SELECT id, name, kind, base_url, api_key, model, effort, price_in, price_out, price_cached, currency, created_at
    FROM connections;
DROP TABLE connections;
ALTER TABLE connections_new RENAME TO connections;
